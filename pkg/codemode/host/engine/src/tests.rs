use super::*;
use bridge::{
    CALL, CONSOLE, DELTA, EMPTY, IMAGE, INITIAL, MAX_PAYLOAD, MAX_SOURCE, READ, SELECT, SOURCE,
    SOURCE_WITH_STATE, TEXT, WAIT,
};
use std::sync::{mpsc, Mutex};
use std::time::Duration;

const READ_SOURCE: &str =
    "i64.const 0 i32.const 0 i32.const 131072 i32.const 65536 call $read drop";
const READ_INITIAL: &str =
    "i64.const -1 i32.const 0 i32.const 131072 i32.const 65536 call $read drop";
const REQUEST: &str = "i64.const 1 i32.const 0 i32.const 1 call $submit";
const SECOND: &str = "i64.const 2 i32.const 0 i32.const 1 call $submit";
const WAIT_READ: &str = "call $wait i32.const 0 i32.const 131072 i32.const 65536 call $read drop";
const FINISH: &str = "i32.const 2 i32.const 0 i32.const 1 call $result";

struct Vm {
    run: Run,
    out: Vec<u8>,
    yields: usize,
    issued: u64,
}

impl Vm {
    fn new(module: &Module) -> Result<Self, Error> {
        Ok(Self {
            run: Run::new(module)?,
            out: vec![0; CHUNK],
            yields: 0,
            issued: 0,
        })
    }

    fn bundled() -> Self {
        static MODULE: OnceLock<Module> = OnceLock::new();
        Self::new(MODULE.get_or_init(|| compile(GUEST).unwrap())).unwrap()
    }

    fn peak(&self) -> usize {
        self.run.memory.data_size(&self.run.store)
    }

    fn step(&mut self, frame: Frame, data: &[u8]) -> Result<Frame, Error> {
        let mut next = self.run.step(frame, data, &mut self.out)?;
        while next.kind == 0 {
            self.yields += 1;
            assert!(self.yields < 100_000);
            next = self.run.step(Frame::default(), &[], &mut self.out)?;
        }
        if next.kind == CALL && next.offset == 0 {
            self.issued += 1;
            assert_eq!(next.id, self.issued);
        }
        Ok(next)
    }

    fn poll(&mut self) -> Result<Frame, Error> {
        self.step(Frame::default(), &[])
    }

    fn select(&mut self, id: u64) -> Result<(), Error> {
        let next = self.step(selection(id), &[])?;
        assert_eq!(
            next,
            Frame {
                id,
                ..Frame::control(READ)
            }
        );
        Ok(())
    }

    fn begin_reply(&mut self, id: u64) -> Result<(), Error> {
        assert_eq!(self.poll()?, Frame::control(WAIT));
        self.select(id)
    }

    fn send(&mut self, id: u64, kind: i32, data: &[u8]) -> Result<Frame, Error> {
        if id == 0 {
            assert_eq!(self.poll()?, Frame::control(READ));
        }
        let mut offset = 0;
        loop {
            let end = (offset + CHUNK).min(data.len());
            let frame = Frame {
                id,
                kind,
                offset: offset as u32,
                total: data.len() as u32,
                len: (end - offset) as u32,
            };
            let next = self.step(frame, &data[offset..end])?;
            if end == data.len() {
                return Ok(next);
            }
            assert_eq!(next.kind, READ);
            assert_eq!(next.id, id);
            assert_eq!(next.offset as usize, end);
            offset = end;
        }
    }

    fn event(&mut self, id: u64, kind: i32, data: &[u8]) -> Result<(i32, String), Error> {
        if id != 0 {
            self.begin_reply(id)?;
        }
        let first = self.send(id, kind, data)?;
        self.message(first)
    }

    fn message(&mut self, first: Frame) -> Result<(i32, String), Error> {
        assert_eq!(first.id, if first.kind == CALL { self.issued } else { 0 });
        let mut frame = first;
        let mut message = Vec::with_capacity(frame.total as usize);
        loop {
            assert_eq!(
                (frame.kind, frame.id, frame.total),
                (first.kind, first.id, first.total)
            );
            assert_eq!(frame.offset as usize, message.len());
            message.extend_from_slice(&self.out[..frame.len as usize]);
            if message.len() == frame.total as usize {
                break;
            }
            frame = self.poll()?;
        }
        if matches!(first.kind, 2..=4 | EMPTY) {
            assert_eq!(self.poll()?, Frame::control(CLOSED));
        }
        let text = String::from_utf8(message).map_err(|_| Error::new("invalid UTF-8"))?;
        Ok((first.kind, text))
    }
}

fn selection(id: u64) -> Frame {
    Frame {
        id,
        ..Frame::control(SELECT)
    }
}

fn module(imports: &str, body: &str) -> Result<Vm, Error> {
    let bytes = wat::parse_str(format!(
        r#"(module {imports}
          (import "env" "bd_read_v2" (func $read (param i64 i32 i32 i32) (result i64)))
          (import "env" "bd_submit_v2" (func $submit (param i64 i32 i32)))
          (import "env" "bd_wait_v2" (func $wait (result i64)))
          (import "env" "bd_result_v2" (func $result (param i32 i32 i32)))
          (memory (export "memory") 4)
          (data (i32.const 0) "x")
          (func (export "_start") (local $n i32) {body}))"#
    ))
    .unwrap();
    Vm::new(&compile(&bytes)?)
}

fn fixture(body: &str) -> Vm {
    module("", &format!("{READ_SOURCE} {body}")).unwrap()
}

fn selected_fixture(tail: &str) -> Vm {
    let mut vm = fixture(&format!("{REQUEST} {WAIT_READ} {tail}"));
    assert_eq!(vm.send(0, SOURCE, b"x").unwrap().kind, CALL);
    vm.begin_reply(1).unwrap();
    vm
}

#[test]
fn bundled_interpreter() {
    let start = std::time::Instant::now();
    let mut vm = Vm::bundled();
    let source = br#"return await Tools.read({path:"index.txt"})"#;
    let (code, message) = vm.event(0, SOURCE, source).unwrap();
    assert_eq!(code, CALL, "{message}");
    assert_eq!(message, r#"{"name":"read","args":{"path":"index.txt"}}"#);
    assert_eq!(
        vm.event(1, 8, b"read once").unwrap(),
        (2, "read once".into())
    );
    assert!(vm.poll().is_err());
    eprintln!(
        "read: {:?}, linear memory: {} B",
        start.elapsed(),
        vm.peak()
    );
}

#[test]
fn bundled_emissions_surround_a_real_call_and_distinguish_null_from_exit() {
    let mut vm = Vm::bundled();
    let source =
        br#"text(""); let x = await Tools.read({path:"f"}); console.log(x, "ok"); return null"#;
    assert_eq!(vm.event(0, SOURCE, source).unwrap(), (TEXT, String::new()));
    let call = vm.poll().unwrap();
    assert_eq!((call.kind, call.id), (CALL, 1));
    assert_eq!(
        vm.event(1, 8, b"read").unwrap(),
        (CONSOLE, "read ok".into())
    );
    let returned = vm.poll().unwrap();
    assert_eq!((returned.kind, returned.id, returned.len), (2, 0, 4));
    assert_eq!(&vm.out[..4], b"null");
    assert_eq!(vm.poll().unwrap(), Frame::control(CLOSED));
    let mut vm = Vm::bundled();
    let exit = br#"exit(); await Tools.read({path:"never"})"#;
    assert_eq!(vm.event(0, SOURCE, exit).unwrap(), (EMPTY, String::new()));
}

fn bundled_pair(tail: &str) -> Vm {
    let source =
        format!(r#"let a = Tools.read({{path:"a"}}); let b = Tools.read({{path:"b"}}); {tail}"#);
    let mut vm = Vm::bundled();
    let (kind, text) = vm.event(0, SOURCE, source.as_bytes()).unwrap();
    assert_eq!(kind, CALL, "{text}");
    assert_eq!(text, r#"{"name":"read","args":{"path":"a"}}"#);
    let second = vm.poll().unwrap();
    assert_eq!((second.kind, second.id), (CALL, 2));
    assert_eq!(
        &vm.out[..second.len as usize],
        br#"{"name":"read","args":{"path":"b"}}"#
    );
    vm
}

#[test]
fn bundled_race_reuses_a_loser_or_discards_it_on_return() {
    let mut vm = bundled_pair("text(await Promise.race([a,b])); return await a");
    assert_eq!(vm.event(2, 8, b"B").unwrap(), (TEXT, "B".into()));
    assert_eq!(vm.event(1, 8, b"A").unwrap(), (2, "A".into()));
    let mut vm = bundled_pair("return await Promise.race([a,b])");
    assert_eq!(vm.event(2, 8, b"B").unwrap(), (2, "B".into()));
    assert!(vm.step(selection(1), &[]).is_err());
    assert!(vm.send(1, 8, b"late").is_err());

    let (kind, reason) = Vm::bundled()
        .event(0, SOURCE, b"return await Promise.race([])")
        .unwrap();
    assert_eq!(kind, 3);
    assert!(reason.contains("never_resolving_promise"), "{reason}");
}

#[test]
fn bundled_runs_isolate_overlapping_request_ids_and_bad_replies() {
    let mut first = bundled_pair("return await Promise.race([a,b])");
    let mut second = bundled_pair("return await Promise.race([a,b])");
    first.begin_reply(2).unwrap();
    second.begin_reply(2).unwrap();
    assert!(first.send(1, 8, b"wrong").is_err());
    let result = second.send(2, 8, b"second").unwrap();
    assert_eq!(second.message(result).unwrap(), (2, "second".into()));
    assert!(first.send(2, 8, b"retry").is_err());
}

#[test]
fn bundled_rejection_resumes_any_and_all_settled_without_new_calls() {
    for (method, expected) in [
        ("any", "A"),
        (
            "allSettled",
            r#"[{"status":"fulfilled","value":"A"},{"status":"rejected","reason":"tool_error"}]"#,
        ),
    ] {
        let mut vm = bundled_pair(&format!("return await Promise.{method}([a,b])"));
        vm.begin_reply(2).unwrap();
        assert_eq!(vm.send(2, 9, b"failed").unwrap(), Frame::control(WAIT));
        vm.select(1).unwrap();
        let result = vm.send(1, 8, b"A").unwrap();
        assert_eq!(vm.message(result).unwrap(), (2, expected.into()));
        assert_eq!(vm.issued, 2);
    }
}

#[test]
fn bundled_all_refills_every_slot_and_preserves_input_order() {
    let reads = (1..=65)
        .map(|id| format!(r#"Tools.read({{path:"p{id}"}})"#))
        .collect::<Vec<_>>()
        .join(",");
    let source = format!("return await Promise.all([{reads}])");
    let mut vm = Vm::bundled();
    let mut next = vm.send(0, SOURCE, source.as_bytes()).unwrap();
    for id in 1..=65 {
        let call = format!(r#"{{"name":"read","args":{{"path":"p{id}"}}}}"#);
        assert_eq!(vm.message(next).unwrap(), (CALL, call));
        next = vm.poll().unwrap();
        if id >= 32 {
            assert_eq!(next, Frame::control(WAIT));
            vm.select(id).unwrap();
            next = vm.send(id, 8, id.to_string().as_bytes()).unwrap();
        }
    }
    for id in (1..32).rev() {
        assert_eq!(next, Frame::control(WAIT));
        vm.select(id).unwrap();
        next = vm.send(id, 8, id.to_string().as_bytes()).unwrap();
    }
    let ordered = (1..=65)
        .map(|id| format!(r#""{id}""#))
        .collect::<Vec<_>>()
        .join(",");
    assert_eq!(vm.message(next).unwrap(), (2, format!("[{ordered}]")));
    assert_eq!(vm.issued, 65);
}

#[test]
fn bundled_chunked_utf8_and_peak_memory() {
    let mut vm = Vm::bundled();
    let mut source = r#"let x = await Tools.read({path:"f"}); await Tools.write({path:"g",content:x}); return x"#.to_owned();
    source.push_str(&" ".repeat(MAX_SOURCE as usize - source.len()));
    assert_eq!(vm.event(0, SOURCE, source.as_bytes()).unwrap().0, CALL);
    let text = format!(
        "{}🍎{}",
        "x".repeat(CHUNK - 1),
        "y".repeat((1 << 20) - CHUNK - 3)
    );
    assert_eq!(text.len(), 1 << 20);
    let (code, request) = vm.event(1, 8, text.as_bytes()).unwrap();
    assert_eq!(code, CALL);
    assert_eq!(
        request,
        format!(r#"{{"name":"write","args":{{"path":"g","content":"{text}"}}}}"#)
    );
    assert_eq!(vm.event(2, 8, b"").unwrap(), (2, text));
    assert!(vm.peak() < MEMORY_LIMIT);
    eprintln!("8 MiB source, 1 MiB reply/request/return, peak linear memory: {} B, host scratch: {} B, fuel yields: {}", vm.peak(), vm.out.capacity(), vm.yields);
}

#[test]
fn bundled_depth_and_escape_peak_memory() {
    let mut vm = Vm::bundled();
    let escaped = r#"\ud83c\udf4e\"\\\n"#.repeat(65536);
    let source = format!(
        r#"fn f(i) {{ if i == 32 {{ return "ok" }}; return f(i+1) }}
        let key = {}"{escaped}"{}
        let value = (await Tools.list_namespaces()).a{}
        if value == key {{ return f(1) }}
        return "unexpected""#,
        "(".repeat(32),
        ")".repeat(32),
        "[0]".repeat(31)
    );
    let payload = format!(r#"{{"a":{}"{escaped}"{}}}"#, "[".repeat(31), "]".repeat(31));
    let (code, request) = vm.event(0, SOURCE, source.as_bytes()).unwrap();
    assert_eq!(code, CALL, "{request}");
    assert_eq!(
        vm.event(1, 8, payload.as_bytes()).unwrap(),
        (2, "ok".into())
    );
    eprintln!(
        "depth 32 expressions, JSON and calls, {} escaped bytes, peak linear memory: {} B, fuel yields: {}",
        escaped.len(), vm.peak(), vm.yields
    );
}

#[test]
fn bundled_rejects_invalid_utf8_and_stale_ids() {
    let source = br#"return await Tools.read({path:"f"})"#;
    let mut vm = Vm::bundled();
    assert_eq!(vm.event(0, SOURCE, source).unwrap().0, CALL);
    let (status, error) = vm.event(1, 8, b"\xff").unwrap();
    assert_eq!(status, 3);
    assert!(error.contains("invalid_utf8"));
    for id in [0, 2, u64::MAX] {
        let mut vm = Vm::bundled();
        assert_eq!(vm.event(0, SOURCE, source).unwrap().0, CALL);
        vm.begin_reply(1).unwrap();
        let frame = Frame {
            id,
            ..Frame::control(8)
        };
        assert!(vm.step(frame, b"").is_err());
        assert!(vm.send(1, 8, b"retry").is_err());
    }
    let mut vm = Vm::bundled();
    let twice = br#"await Tools.read({path:"a"}); return await Tools.read({path:"b"})"#;
    assert_eq!(vm.event(0, SOURCE, twice).unwrap().0, CALL);
    assert_eq!(vm.event(1, 8, b"ok").unwrap().0, CALL);
    vm.begin_reply(2).unwrap();
    assert!(vm.send(1, 8, b"late").is_err());
    assert!(vm.send(2, 8, b"retry").is_err());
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
        assert!(module(
            &import,
            "i32.const 1 i32.const 0 i32.const 1 i32.const 64 call $io drop"
        )
        .is_err());
    }
    for import in [
        r#"(import "env" "bd_call_v1" (func $legacy))"#,
        r#"(import "env" "bd_call_v2" (func $legacy (param i64 i32 i32 i32 i32) (result i64)))"#,
        r#"(import "env" "bd_script_id_v2" (func $run (param i64) (result i64)))"#,
    ] {
        assert!(module(import, "").is_err());
    }
}

#[test]
fn validate_submission_ids_and_buffers_before_transfer() {
    for (id, ptr, len) in [
        (1, -1, 1),
        (1, 0, -1),
        (1, 0, 0),
        (1, 262144, 1),
        (1, 262143, 2),
        (-1, 0, 1),
        (0, 0, 1),
        (2, 0, 1),
    ] {
        let body = format!("i64.const {id} i32.const {ptr} i32.const {len} call $submit");
        assert!(fixture(&body).send(0, SOURCE, b"x").is_err());
    }
    for body in [REQUEST, WAIT_READ, FINISH] {
        assert!(module("", body).unwrap().poll().is_err());
    }
    for (ptr, cap) in [(-1, 65536), (262144, 65536), (65536, 65535), (0, -1)] {
        let read = format!("i32.const 0 i32.const {ptr} i32.const {cap} call $read drop");
        assert!(module("", &format!("i64.const 0 {read}"))
            .unwrap()
            .poll()
            .is_err());
        let mut vm = fixture(&format!("{REQUEST} call $wait {read}"));
        assert_eq!(vm.send(0, SOURCE, b"x").unwrap().kind, CALL);
        assert_eq!(vm.poll().unwrap(), Frame::control(WAIT));
        assert!(vm.select(1).is_err());
    }
    let mut vm = fixture(&format!("{REQUEST} {REQUEST}"));
    assert_eq!(vm.send(0, SOURCE, b"x").unwrap().kind, CALL);
    assert!(vm.poll().is_err());
    assert!(selected_fixture(REQUEST).send(1, 8, b"ok").is_err());
}

fn waiting_pair(tail: &str) -> Vm {
    let mut vm = fixture(&format!("{REQUEST} {SECOND} {tail}"));
    assert_eq!(vm.send(0, SOURCE, b"x").unwrap().kind, CALL);
    assert_eq!(vm.poll().unwrap().kind, CALL);
    assert_eq!(vm.poll().unwrap(), Frame::control(WAIT));
    vm
}

#[test]
fn wait_rejects_early_unknown_malformed_duplicate_and_late_selections() {
    assert!(fixture(WAIT_READ).send(0, SOURCE, b"x").is_err());
    assert!(selected_fixture(WAIT_READ).send(1, 8, b"").is_err());
    for len in [1, CHUNK + 1] {
        let mut vm = fixture(&format!(
            "i64.const 1 i32.const 0 i32.const {len} call $submit {WAIT_READ}"
        ));
        assert_eq!(vm.send(0, SOURCE, b"x").unwrap().kind, CALL);
        assert!(vm.step(selection(1), &[]).is_err());
        assert!(vm.poll().is_err());
    }
    let body = format!("{WAIT_READ} {WAIT_READ} {FINISH}");
    let valid = selection(1);
    for (frame, data) in [
        (Frame::default(), &[][..]),
        (selection(0), &[]),
        (selection(3), &[]),
        (selection(u64::MAX), &[]),
        (Frame { kind: 8, ..valid }, &[]),
        (
            Frame {
                kind: WAIT,
                ..valid
            },
            &[],
        ),
        (Frame { offset: 1, ..valid }, &[]),
        (Frame { total: 1, ..valid }, &[]),
        (Frame { len: 1, ..valid }, &[]),
        (valid, b"x"),
    ] {
        let mut vm = waiting_pair(&body);
        assert!(vm.step(frame, data).is_err(), "{frame:?}");
        assert!(vm.select(1).is_err());
    }
    let mut vm = waiting_pair(&body);
    vm.select(2).unwrap();
    assert!(vm.select(2).is_err());
    let mut vm = waiting_pair(&body);
    vm.select(2).unwrap();
    assert!(vm.send(1, 8, b"unrelated").is_err());
    let mut vm = waiting_pair(&body);
    vm.select(2).unwrap();
    assert_eq!(vm.send(2, 8, b"done").unwrap(), Frame::control(WAIT));
    assert!(vm.select(2).is_err());
    assert!(vm.select(1).is_err());
}

#[test]
fn guest_must_read_the_selected_id_before_other_operations() {
    for bad in [
        "i64.const 2 i32.const 0 i32.const 131072 i32.const 65536 call $read drop",
        "i64.const 1 i32.const 1 i32.const 131072 i32.const 65536 call $read drop",
        "i64.const 3 i32.const 0 i32.const 1 call $submit",
        "i32.const 15 i32.const 0 i32.const 1 call $result",
        WAIT_READ,
        FINISH,
        READ_SOURCE,
    ] {
        let mut vm = waiting_pair(&format!("call $wait drop {bad}"));
        assert!(vm.select(1).is_err());
        assert!(vm.select(2).is_err());
    }
    let mut vm = fixture(&format!(
        "{REQUEST} i64.const 1 i32.const 0 i32.const 131072 i32.const 65536 call $read drop"
    ));
    assert_eq!(vm.send(0, SOURCE, b"x").unwrap().kind, CALL);
    assert!(vm.poll().is_err());
}

#[test]
fn request_count_is_bounded_even_for_a_guest_that_never_waits() {
    let requests = (1..=33)
        .map(|id| format!("i64.const {id} i32.const 0 i32.const 1 call $submit "))
        .collect::<String>();
    let mut vm = fixture(&requests);
    assert_eq!(vm.send(0, SOURCE, b"x").unwrap().kind, CALL);
    for id in 2..=32 {
        let call = vm.poll().unwrap();
        assert_eq!((call.kind, call.id), (CALL, id));
    }
    assert!(vm.poll().is_err());
    assert!(vm.select(1).is_err());
}

#[test]
fn aggregate_request_bytes_refill_only_for_the_selected_id() {
    let grow = "i32.const 1021 memory.grow drop";
    let large = MAX_PAYLOAD - 2;
    let mut vm = fixture(&format!(
        "{grow}
        i64.const 1 i32.const 0 i32.const {large} call $submit
        {SECOND}
        i64.const 3 i32.const 0 i32.const 1 call $submit
        {WAIT_READ}
        i64.const 4 i32.const 0 i32.const 1 call $submit
        i64.const 5 i32.const 0 i32.const 1 call $submit"
    ));
    let mut frame = vm.send(0, SOURCE, b"x").unwrap();
    for offset in (0..large).step_by(CHUNK) {
        assert_eq!(
            frame,
            Frame {
                id: 1,
                kind: CALL,
                offset,
                total: large,
                len: (large - offset).min(CHUNK as u32)
            }
        );
        frame = vm.poll().unwrap();
    }
    assert_eq!((frame.kind, frame.id), (CALL, 2));
    let third = vm.poll().unwrap();
    assert_eq!((third.kind, third.id), (CALL, 3));
    vm.begin_reply(2).unwrap();
    let fourth = vm.send(2, 8, b"").unwrap();
    assert_eq!((fourth.kind, fourth.id), (CALL, 4));
    assert!(vm.poll().is_err());
    drop(vm);
    let too_big = format!(
        "{grow} i64.const 1 i32.const 0 i32.const {} call $submit",
        MAX_PAYLOAD + 1
    );
    assert!(fixture(&too_big).send(0, SOURCE, b"x").is_err());
}

#[test]
fn selection_and_reply_header_survive_fuel_yields_before_read() {
    let work = "i32.const 2200 local.set $n (loop i32.const 0 i32.const 0 i32.const 131072 memory.copy local.get $n i32.const 1 i32.sub local.tee $n br_if 0)";
    let body = format!(
        "call $wait {work} i32.const 0 i32.const 131072 i32.const 65536 call $read
        i64.const {} i64.ne if unreachable end
        i32.const 2 i32.const 131072 i32.const 2 call $result",
        (8u64 << 32) | 2
    );
    for early in [true, false] {
        let mut vm = waiting_pair(&body);
        assert_eq!(
            vm.run.step(selection(2), &[], &mut vm.out).unwrap(),
            Frame::default()
        );
        if early {
            assert!(vm.send(2, 8, b"ok").is_err());
            continue;
        }
        assert_eq!(
            vm.poll().unwrap(),
            Frame {
                id: 2,
                ..Frame::control(READ)
            }
        );
        let result = vm.send(2, 8, b"ok").unwrap();
        assert_eq!(vm.message(result).unwrap(), (2, "ok".into()));
        assert!(vm.select(1).is_err());
    }
}

#[test]
fn malformed_frames_eof_and_duplicate_results_are_fatal() {
    let mut vm = fixture(FINISH);
    assert!(vm.step(Frame::control(SOURCE), &[]).is_err());
    for (kind, offset, total, len) in [
        (SOURCE, 0, 0, 0),
        (SOURCE, 0, MAX_SOURCE + 1, 1),
        (SOURCE, u32::MAX, 1, 1),
        (SOURCE, 0, 1, 2),
        (SOURCE, 0, 2, 1),
        (8, 0, 1, 1),
    ] {
        let mut vm = fixture(FINISH);
        assert_eq!(vm.poll().unwrap().kind, READ);
        let frame = Frame {
            id: 0,
            kind,
            offset,
            total,
            len,
        };
        assert!(vm.step(frame, b"x").is_err());
    }
    for body in [
        String::new(),
        READ_SOURCE.into(),
        format!("{FINISH} {FINISH}"),
        format!("{FINISH} {REQUEST}"),
        format!("{FINISH} unreachable"),
        FINISH.replace("const 2 ", "const 1 "),
        FINISH.replace("const 2 ", "const 4 "),
        FINISH.replace("const 0 ", "const -1 "),
    ] {
        assert!(fixture(&body).event(0, SOURCE, b"x").is_err());
    }
}

fn result_frame(kind: i32, len: usize) -> String {
    format!("i32.const {kind} i32.const 0 i32.const {len} call $result")
}

fn initial_fixture(tail: &str) -> Vm {
    let mut vm = fixture(&format!("{READ_INITIAL} {tail}"));
    assert_eq!(
        vm.send(0, SOURCE_WITH_STATE, b"x").unwrap(),
        Frame {
            id: u64::MAX,
            ..Frame::control(READ)
        }
    );
    vm
}

#[test]
fn private_state_requires_an_announced_single_initial_transfer() {
    assert!(fixture(READ_INITIAL).send(0, SOURCE, b"x").is_err());
    for body in [READ_SOURCE, REQUEST, FINISH, WAIT_READ] {
        assert!(fixture(body).send(0, SOURCE_WITH_STATE, b"x").is_err());
    }
    assert!(initial_fixture(READ_INITIAL)
        .send(u64::MAX, INITIAL, b"x")
        .is_err());
    let first = Frame {
        id: u64::MAX,
        total: 1,
        len: 1,
        ..Frame::control(INITIAL)
    };
    for frame in [
        Frame { id: 0, ..first },
        Frame { id: 1, ..first },
        Frame { kind: 8, ..first },
        Frame { offset: 1, ..first },
        Frame { total: 2, ..first },
        Frame {
            total: 0,
            len: 0,
            ..first
        },
    ] {
        let mut vm = initial_fixture(FINISH);
        assert!(vm.step(frame, &b"x"[..frame.len as usize]).is_err());
        assert!(vm.step(first, b"x").is_err());
    }
}

#[test]
fn private_state_enforces_independent_source_and_initial_bounds_and_exact_chunks() {
    let chunk = vec![0; CHUNK];
    let read = "i64.const -1 i32.const 65536 i32.const 131072 i32.const 65536 call $read drop";
    for (kind, id, limit) in [
        (SOURCE_WITH_STATE, 0, MAX_SOURCE),
        (INITIAL, u64::MAX, MAX_PAYLOAD),
    ] {
        for total in [limit, limit + 1] {
            let mut vm = if kind == INITIAL {
                initial_fixture(read)
            } else {
                let mut vm = fixture(&read.replace("const -1", "const 0"));
                assert_eq!(vm.poll().unwrap().kind, READ);
                vm
            };
            let first = Frame {
                id,
                kind,
                offset: 0,
                total,
                len: CHUNK as u32,
            };
            let next = vm.step(first, &chunk);
            assert_eq!(next.is_ok(), total == limit);
            if let Ok(request) = next {
                assert_eq!(
                    (request.kind, request.id, request.offset),
                    (READ, id, first.len)
                );
                let mut frame = Frame {
                    offset: first.len,
                    ..first
                };
                if kind == INITIAL {
                    frame.total -= 1;
                } else {
                    frame.kind = SOURCE;
                }
                assert!(vm.step(frame, &chunk).is_err());
            }
        }
    }
}

#[test]
fn private_state_delta_is_nonempty_and_can_only_precede_success() {
    let delta = result_frame(DELTA, 1);
    assert!(fixture(&result_frame(DELTA, 0))
        .send(0, SOURCE, b"x")
        .is_err());
    for tail in [
        "",
        "unreachable",
        &delta,
        SECOND,
        WAIT_READ,
        READ_INITIAL,
        &result_frame(TEXT, 1),
        &result_frame(3, 1),
        &result_frame(4, 0),
        &result_frame(EMPTY, 1),
    ] {
        let mut vm = fixture(&format!("{REQUEST} {delta} {tail}"));
        assert_eq!(vm.send(0, SOURCE, b"x").unwrap().kind, CALL);
        assert_eq!(vm.poll().unwrap().kind, DELTA);
        assert!(vm.poll().is_err(), "{tail}");
        assert!(vm.poll().is_err());
    }
    for terminal in [FINISH, &result_frame(EMPTY, 0)] {
        let mut vm = fixture(&format!("{delta} {terminal}"));
        assert_eq!(vm.event(0, SOURCE, b"x").unwrap(), (DELTA, "x".into()));
        assert!(matches!(vm.poll().unwrap().kind, 2 | EMPTY));
        assert_eq!(vm.poll().unwrap(), Frame::control(CLOSED));
    }
}

#[test]
fn private_state_delta_has_its_own_payload_limit() {
    for len in [MAX_PAYLOAD, MAX_PAYLOAD + 1] {
        let delta = result_frame(DELTA, len as usize);
        let mut vm = fixture(&format!(
            "i32.const 1021 memory.grow drop {REQUEST} {delta} {FINISH}"
        ));
        assert_eq!(vm.send(0, SOURCE, b"x").unwrap().kind, CALL);
        if len > MAX_PAYLOAD {
            assert!(vm.poll().is_err());
            continue;
        }
        for offset in (0..len).step_by(CHUNK) {
            assert_eq!(
                vm.poll().unwrap(),
                Frame {
                    total: len,
                    offset,
                    len: CHUNK as u32,
                    ..Frame::control(DELTA)
                }
            );
        }
        assert_eq!(vm.poll().unwrap().kind, 2);
        assert_eq!(vm.poll().unwrap(), Frame::control(CLOSED));
    }
}

#[test]
fn emissions_resume_after_zero_or_many_bytes_without_reply_or_tool_ids() {
    let text = result_frame(TEXT, 0);
    let image = result_frame(IMAGE, CHUNK + 1);
    let console = result_frame(CONSOLE, 0);
    let empty = result_frame(EMPTY, 0);
    let mut vm = fixture(&format!(
        "{text} {REQUEST} {WAIT_READ} {image} {console} {SECOND} {WAIT_READ} {empty}"
    ));
    assert_eq!(vm.send(0, SOURCE, b"x").unwrap(), Frame::control(TEXT));
    let call = vm.poll().unwrap();
    assert_eq!((call.kind, call.id), (CALL, 1));
    let first = Frame {
        total: CHUNK as u32 + 1,
        len: CHUNK as u32,
        ..Frame::control(IMAGE)
    };
    vm.begin_reply(1).unwrap();
    assert_eq!(vm.send(1, 8, b"reply").unwrap(), first);
    assert_eq!(vm.out[0], b'x');
    assert_eq!(
        vm.poll().unwrap(),
        Frame {
            offset: CHUNK as u32,
            len: 1,
            ..first
        }
    );
    assert_eq!(vm.poll().unwrap(), Frame::control(CONSOLE));
    let call = vm.poll().unwrap();
    assert_eq!((call.kind, call.id), (CALL, 2));
    vm.begin_reply(2).unwrap();
    assert_eq!(vm.send(2, 8, b"").unwrap(), Frame::control(EMPTY));
    assert_eq!(vm.poll().unwrap(), Frame::control(CLOSED));
    assert!(vm.poll().is_err());
}

#[test]
fn emissions_reject_unsolicited_input_bad_terminals_and_early_exit_in_isolation() {
    let text = result_frame(TEXT, 0);
    let empty = result_frame(EMPTY, 0);
    for kind in [TEXT, IMAGE, CONSOLE, EMPTY] {
        let body = result_frame(kind, 0);
        assert!(module("", &body).unwrap().poll().is_err());
        let out_of_bounds = body.replacen("i32.const 0", "i32.const 262145", 1);
        assert!(fixture(&out_of_bounds).send(0, SOURCE, b"x").is_err());
    }
    for body in [
        result_frame(EMPTY, 1),
        result_frame(19, 0),
        format!("{empty} {text}"),
        format!("{empty} {empty}"),
        format!("{empty} {REQUEST}"),
        format!("{FINISH} {text}"),
    ] {
        assert!(fixture(&body).event(0, SOURCE, b"x").is_err());
    }
    for tail in ["", "unreachable", READ_SOURCE] {
        let mut vm = fixture(&format!("{text} {tail}"));
        assert_eq!(vm.send(0, SOURCE, b"x").unwrap(), Frame::control(TEXT));
        assert!(vm.poll().is_err());
        assert!(vm.poll().is_err());
    }
    for len in [0, 1, CHUNK + 1] {
        let emit = result_frame(TEXT, len);
        let mut vm = fixture(&format!("{emit} {empty}"));
        assert_eq!(vm.send(0, SOURCE, b"x").unwrap().kind, TEXT);
        assert!(vm.send(1, 8, b"").is_err());
        assert!(vm.poll().is_err());
    }
    assert_eq!(fixture(&empty).event(0, SOURCE, b"x").unwrap().0, EMPTY);
}

#[test]
fn replies_require_exact_status_length_and_continuation() {
    for kind in [8, 9, 10, 12, 13, 14] {
        assert_eq!(selected_fixture(FINISH).send(1, kind, b"").unwrap().kind, 2);
    }
    for kind in [0, 7, 11, 15, WAIT, SELECT] {
        let mut vm = selected_fixture(FINISH);
        let frame = Frame {
            id: 1,
            ..Frame::control(kind)
        };
        assert!(vm.step(frame, &[]).is_err());
    }
    let read = "i64.const 1 i32.const 65536 i32.const 131072 i32.const 65536 call $read drop";
    let first = Frame {
        id: 1,
        kind: 8,
        offset: 0,
        total: CHUNK as u32 + 1,
        len: CHUNK as u32,
    };
    for total in [MAX_PAYLOAD - 1, MAX_PAYLOAD, MAX_PAYLOAD + 1] {
        let mut vm = selected_fixture(&format!("{read} {FINISH}"));
        let next = vm.step(Frame { total, ..first }, &vec![0; CHUNK]);
        assert_eq!(next.is_ok(), total <= MAX_PAYLOAD);
    }
    let last = Frame {
        offset: CHUNK as u32,
        len: 1,
        ..first
    };
    for frame in [
        Frame { id: 2, ..last },
        Frame { offset: 0, ..last },
        Frame { kind: 9, ..last },
        Frame {
            total: first.total + 1,
            len: 2,
            ..last
        },
        Frame::default(),
    ] {
        let mut vm = selected_fixture(&format!("{read} {FINISH}"));
        assert_eq!(vm.step(first, &vec![0; CHUNK]).unwrap().kind, READ);
        assert!(vm.step(frame, &vec![0; frame.len as usize]).is_err());
    }
    for bad in [
        read.replace("i64.const 1", "i64.const 0"),
        read.replacen("65536", "65537", 1),
        result_frame(TEXT, 0),
        result_frame(EMPTY, 0),
        FINISH.into(),
    ] {
        let mut vm = selected_fixture(&bad);
        assert!(vm.step(first, &vec![0; CHUNK]).is_err());
    }
}

#[test]
fn memory_growth_to_ceiling_and_oom_are_isolated() {
    let mut vm = fixture(&format!("i32.const 4092 memory.grow drop {FINISH}"));
    assert_eq!(vm.event(0, SOURCE, b"x").unwrap().0, 2);
    assert_eq!(vm.peak(), MEMORY_LIMIT);
    eprintln!("peak linear memory: {} B", vm.peak());
    drop(vm);
    let mut vm = fixture(&format!("i32.const 4093 memory.grow drop {FINISH}"));
    assert!(vm.send(0, SOURCE, b"x").is_err());
    assert_eq!(vm.peak(), 4 * 65536);
    assert_eq!(fixture(FINISH).event(0, SOURCE, b"x").unwrap().0, 2);
}

#[test]
fn ffi_step_distinguishes_vm_limits_from_bad_frames_and_other_traps() {
    static QUEUE: Mutex<admission::Slots> = Mutex::new(admission::Slots::new());
    let source = Frame {
        total: 1,
        len: 1,
        ..Frame::control(SOURCE)
    };
    let over_limit = "i32.const 4093 memory.grow drop";
    for (body, input, expected) in [
        (over_limit, source, -2),
        ("call $recurse", source, -3),
        ("ref.null func i32.const 65537 table.grow drop", source, -1),
        ("i32.const 262144 i32.load drop", source, -1),
        (over_limit, Frame::control(SOURCE), -1),
        ("", source, 0),
    ] {
        let bytes = wat::parse_str(format!(
            r#"(module
              (import "env" "bd_read_v2" (func $read (param i64 i32 i32 i32) (result i64)))
              (import "env" "bd_result_v2" (func $result (param i32 i32 i32)))
              (memory (export "memory") 4)
              (table 0 funcref)
              (func $recurse call $recurse)
              (func (export "_start") {READ_SOURCE} {body} {FINISH}))"#
        ))
        .unwrap();
        let module = compile(&bytes).unwrap();
        let mut instance = Instance {
            ticket: Ticket::enqueue(&QUEUE).unwrap(),
            run: None,
        };
        assert_eq!(instance.admit(|| Run::new(&module).ok()), Some(1));
        let mut out = vec![0; CHUNK];
        let mut step = |mut frame: Frame, data: &[u8]| {
            let status = unsafe {
                bd_script_step_v2(
                    &mut instance,
                    &mut frame,
                    data.as_ptr(),
                    data.len(),
                    out.as_mut_ptr(),
                    out.len(),
                )
            };
            (status, frame)
        };
        assert_eq!(step(Frame::default(), &[]), (0, Frame::control(READ)));
        let (status, event) = step(input, b"x");
        assert_eq!(status, expected, "{body}, {input:?}");
        if status == 0 {
            assert_eq!(event.kind, 2);
            assert_eq!(step(Frame::default(), &[]), (0, Frame::control(CLOSED)));
        }
        assert_eq!(step(Frame::default(), &[]).0, -1);
    }
}

#[test]
fn fuel_renews_past_the_former_lifetime_cap() {
    let mut vm = fixture(&format!(
        "i32.const 260000 local.set $n (loop i32.const 0 i32.const 0 i32.const 131072 memory.copy local.get $n i32.const 1 i32.sub local.tee $n br_if 0) {FINISH}"
    ));
    assert_eq!(vm.event(0, SOURCE, b"x").unwrap().0, 2);
    assert!(vm.yields > 250, "only {} yields", vm.yields);
    eprintln!("renewed {} fuel slices", vm.yields);
}

#[test]
fn cancellation_releases_the_slot_during_computation_and_between_chunks() {
    static QUEUE: Mutex<admission::Slots> = Mutex::new(admission::Slots::new());
    let mut first = Ticket::enqueue(&QUEUE).unwrap();
    let mut second = Ticket::enqueue(&QUEUE).unwrap();
    assert_eq!(first.admit(), Some(true));
    assert_eq!(second.admit(), Some(true));
    let mut vm = fixture("(loop br 0)");
    let mut waiter = Ticket::enqueue(&QUEUE).unwrap();
    assert_eq!(vm.poll().unwrap().kind, READ);
    let mut instance = Instance {
        ticket: first,
        run: Some(Box::new(vm.run)),
    };
    let run = instance.run.as_mut().unwrap();
    let frame = Frame {
        total: 1,
        len: 1,
        ..Frame::control(SOURCE)
    };
    assert_eq!(run.step(frame, b"x", &mut vm.out).unwrap().kind, 0);
    assert_eq!(
        run.step(Frame::default(), &[], &mut vm.out).unwrap().kind,
        0
    );
    assert_eq!(waiter.admit(), Some(false));
    drop(instance);
    assert_eq!(waiter.admit(), Some(true));
    let mut vm = Vm::bundled();
    assert_eq!(vm.poll().unwrap().kind, READ);
    let chunk = Frame {
        total: 2 * CHUNK as u32,
        len: CHUNK as u32,
        ..Frame::control(SOURCE)
    };
    assert_eq!(vm.step(chunk, &vec![b' '; CHUNK]).unwrap().kind, READ);
    let instance = Instance {
        ticket: second,
        run: Some(Box::new(vm.run)),
    };
    let mut next = Ticket::enqueue(&QUEUE).unwrap();
    assert_eq!(next.admit(), Some(false));
    drop(instance);
    assert_eq!(next.admit(), Some(true));
    drop(waiter);
    drop(next);
    assert_eq!(
        Vm::bundled()
            .event(0, SOURCE, br#"return "fresh""#)
            .unwrap(),
        (2, "fresh".into())
    );
}

#[test]
fn active_ticket_is_held_until_slow_vm_teardown_finishes() {
    static QUEUE: Mutex<admission::Slots> = Mutex::new(admission::Slots::new());
    struct SlowClose {
        started: mpsc::Sender<()>,
        resume: Mutex<mpsc::Receiver<()>>,
    }

    impl Drop for SlowClose {
        fn drop(&mut self) {
            self.started.send(()).unwrap();
            self.resume
                .get_mut()
                .unwrap()
                .recv_timeout(Duration::from_secs(5))
                .unwrap();
        }
    }

    let mut first = Instance {
        ticket: Ticket::enqueue(&QUEUE).unwrap(),
        run: None,
    };
    assert_eq!(first.admit(|| Some(waiting_pair(WAIT_READ).run)), Some(1));
    let mut second = Ticket::enqueue(&QUEUE).unwrap();
    assert_eq!(second.admit(), Some(true));
    let mut third = Ticket::enqueue(&QUEUE).unwrap();
    assert_eq!(third.admit(), Some(false));
    let (started, closing) = mpsc::channel();
    let (proceed, resume) = mpsc::channel();
    wasmi::ExternRef::new(
        &mut first.run.as_mut().unwrap().store,
        SlowClose {
            started,
            resume: Mutex::new(resume),
        },
    );
    let worker = std::thread::spawn(move || {
        closing.recv_timeout(Duration::from_secs(5)).unwrap();
        let during_close = third.admit();
        proceed.send(()).unwrap();
        (during_close, third)
    });
    drop(first);
    let (during_close, mut third) = worker.join().unwrap();
    assert_eq!(during_close, Some(false));
    assert_eq!(third.admit(), Some(true));
}

#[test]
fn failed_initialization_frees_its_slot_on_close_without_replaying() {
    static QUEUE: Mutex<admission::Slots> = Mutex::new(admission::Slots::new());
    let mut active = Ticket::enqueue(&QUEUE).unwrap();
    assert_eq!(active.admit(), Some(true));
    let mut failed = Instance {
        ticket: Ticket::enqueue(&QUEUE).unwrap(),
        run: None,
    };
    let mut queued = Instance {
        ticket: Ticket::enqueue(&QUEUE).unwrap(),
        run: None,
    };
    let bad = wat::parse_str("(module (func $init unreachable) (start $init))").unwrap();
    let bad = compile(&bad).unwrap();
    let status = failed.admit(|| {
        assert_eq!(
            queued.admit(|| panic!("allocated during preparation")),
            Some(0)
        );
        Run::new(&bad).ok()
    });
    assert_eq!(status, None);
    assert!(failed.run.is_none());
    assert_eq!(
        failed.admit(|| panic!("retried failed initialization")),
        None
    );
    assert_eq!(queued.admit(|| panic!("allocated while waiting")), Some(0));
    unsafe { bd_script_close_v2(Box::into_raw(Box::new(failed))) };
    assert_eq!(queued.admit(|| Some(fixture(FINISH).run)), Some(1));
    assert!(queued.run.is_some());
}

#[test]
fn malformed_ffi_buffer_is_fatal_even_with_a_valid_selection() {
    static QUEUE: Mutex<admission::Slots> = Mutex::new(admission::Slots::new());
    let mut instance = Instance {
        ticket: Ticket::enqueue(&QUEUE).unwrap(),
        run: None,
    };
    assert_eq!(
        instance.admit(|| Some(waiting_pair(WAIT_READ).run)),
        Some(1)
    );
    let mut out = vec![0; CHUNK];
    for cap in [CHUNK - 1, CHUNK] {
        let mut frame = selection(1);
        let status = unsafe {
            bd_script_step_v2(
                &mut instance,
                &mut frame,
                std::ptr::null(),
                0,
                out.as_mut_ptr(),
                cap,
            )
        };
        assert_eq!(status, -1);
    }
}

#[test]
fn process_admission_is_fifo_and_only_admitted_instances_allocate_vms() {
    unsafe {
        let handles: Vec<_> = (0..5).map(|_| bd_script_open_v2()).collect();
        assert!(handles.iter().all(|instance| !instance.is_null()));
        assert_eq!(bd_script_id_v2(std::ptr::null_mut()), 0);
        let ids: Vec<_> = handles.iter().map(|&vm| bd_script_id_v2(vm)).collect();
        assert_ne!(ids[0], 0);
        assert!(ids.windows(2).all(|pair| pair[0] + 1 == pair[1]));
        assert_eq!(bd_script_admit_v2(handles[1]), 0);
        assert_eq!(bd_script_admit_v2(handles[0]), 1);
        assert_eq!(bd_script_admit_v2(handles[1]), 1);
        assert_eq!(bd_script_admit_v2(handles[0]), -1);
        assert_eq!(bd_script_id_v2(handles[0]), ids[0]);
        for &instance in &handles[2..] {
            assert_eq!(bd_script_admit_v2(instance), 0);
            assert!((*instance).run.is_none());
        }
        bd_script_close_v2(handles[2]);
        bd_script_close_v2(handles[1]);
        assert_eq!(bd_script_admit_v2(handles[4]), 0);
        assert_eq!(bd_script_admit_v2(handles[3]), 1);
        assert_eq!(bd_script_admit_v2(handles[4]), 0);
        bd_script_close_v2(handles[0]);
        assert_eq!(bd_script_admit_v2(handles[4]), 1);
        assert_eq!(bd_script_id_v2(handles[4]), ids[4]);
        bd_script_close_v2(handles[3]);
        bd_script_close_v2(handles[4]);
    }
}
