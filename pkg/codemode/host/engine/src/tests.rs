use super::*;

fn event(run: &mut Run, reply: &[u8]) -> (i32, String) {
    let mut next = run.step(reply).unwrap();
    while next.0 == 0 {
        next = run.step(&[]).unwrap();
    }
    (next.0, String::from_utf8(next.1).unwrap())
}

#[test]
fn bundled_interpreter() {
    let start = std::time::Instant::now();
    let module = compile(GUEST).unwrap();
    let mut run = Run::new(&module, br#"return await Tools.read({path:"index.txt"})"#).unwrap();
    let (code, message) = event(&mut run, &[]);
    assert_eq!(code, 1, "{message}");
    assert_eq!(
        message,
        r#"{"op":"call","id":1,"name":"read","args":{"path":"index.txt"}}"#
    );
    assert_eq!(
        event(
            &mut run,
            br#"{"id":1,"status":"ok","output":"read once","truncated":false}"#
        ),
        (2, "read once".into())
    );
    eprintln!("cold run: {:?}", start.elapsed());
}

fn fixture(imports: &str, body: &str) -> Result<Run, Error> {
    let bytes = wat::parse_str(format!(r#"(module {imports}
      (memory (export "memory") 6)
      (data (i32.const 0) "{{\22op\22:\22call\22,\22id\22:1,\22name\22:\22write\22,\22args\22:{{}}}}")
      (func (export "_start") {body}))"#)).unwrap();
    Run::new(&compile(&bytes)?, b"")
}

#[test]
fn no_ambient_services_or_stdout_dispatch() {
    for name in [
        "fd_write",
        "fd_read",
        "path_open",
        "environ_get",
        "sock_open",
    ] {
        let import = format!(
            r#"(import "wasi_snapshot_preview1" "{name}" (func $io (param i32 i32 i32 i32) (result i32)))"#
        );
        assert!(fixture(
            &import,
            "i32.const 1 i32.const 0 i32.const 1 i32.const 64 call $io drop"
        )
        .is_err());
    }
}

#[test]
fn validate_both_buffers_before_dispatch() {
    let import = r#"(import "env" "bd_call_v1" (func $call (param i32 i32 i32 i32) (result i32)))"#;
    for (ptr, len, out, cap) in [
        (-1, 1, 0, 327680),
        (0, -1, 0, 327680),
        (0, 1, -1, 327680),
        (0, 1, 0, 327679),
    ] {
        let body = format!(
            "i32.const {ptr} i32.const {len} i32.const {out} i32.const {cap} call $call drop"
        );
        assert!(fixture(import, &body).unwrap().step(&[]).is_err());
    }
}

#[test]
fn memory_fuel_and_result_limits() {
    assert!(fixture("", "i32.const 1024 memory.grow drop")
        .unwrap()
        .step(&[])
        .is_err());
    let mut run = fixture("", "(loop br 0)").unwrap();
    run.slices = 2;
    assert_eq!(run.step(&[]).unwrap().0, 0);
    assert_eq!(run.step(&[]).unwrap().0, -2);
    let import = r#"(import "env" "bd_result_v1" (func $finish (param i32 i32 i32)))"#;
    let ok = "i32.const 2 i32.const 0 i32.const 1 call $finish";
    for body in [
        String::new(),
        format!("{ok} {ok}"),
        format!("{ok} unreachable"),
        ok.replace("const 1 ", "const 1025 "),
    ] {
        assert!(fixture(import, &body).unwrap().step(&[]).is_err());
    }
}
