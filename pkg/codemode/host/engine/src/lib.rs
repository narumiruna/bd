use std::{panic::catch_unwind, panic::AssertUnwindSafe, slice, sync::OnceLock};
use wasmi::{
    Caller, Config, Engine, Error, Linker, Memory, Module, Store, StoreLimits, StoreLimitsBuilder,
    TypedFunc, TypedResumableCall as Call, Val,
};

const GUEST: &[u8] = include_bytes!("../../../../../bin/blood-script.wasm");
const MAX_REPLY: usize = 327680;
const MAX_MESSAGE: usize = 32768;
const SLICE: u64 = 2_000_000;
const SLICES: u32 = 250;

struct State {
    limits: StoreLimits,
    source: Option<Vec<u8>>,
    request: Option<(Memory, usize, Vec<u8>)>,
    result: Option<(i32, Vec<u8>)>,
}

fn memory(caller: &Caller<State>) -> Result<Memory, Error> {
    caller
        .get_export("memory")
        .and_then(|item| item.into_memory())
        .ok_or_else(|| Error::new("missing memory"))
}

fn source(mut caller: Caller<State>, ptr: u32, len: u32) -> Result<i32, Error> {
    let code = caller
        .data_mut()
        .source
        .take()
        .ok_or_else(|| Error::new("duplicate source"))?;
    if code.len() > len as usize {
        return Err(Error::new("short buffer"));
    }
    memory(&caller)?.write(&mut caller, ptr as usize, &code)?;
    Ok(code.len() as i32)
}

fn request(
    mut caller: Caller<State>,
    ptr: u32,
    len: u32,
    out: u32,
    cap: u32,
) -> Result<i32, Error> {
    let mem = memory(&caller)?;
    if caller.data().result.is_some()
        || len as usize > MAX_MESSAGE
        || cap as usize != MAX_REPLY
        || out as usize + MAX_REPLY > mem.data_size(&caller)
    {
        return Err(Error::new("invalid request"));
    }
    let mut data = vec![0; len as usize];
    mem.read(&caller, ptr as usize, &mut data)?;
    caller.data_mut().request = Some((mem, out as usize, data));
    Err(Error::new("awaiting reply"))
}

fn result(mut caller: Caller<State>, kind: i32, ptr: u32, len: u32) -> Result<(), Error> {
    if caller.data().result.is_some() || !(2..=4).contains(&kind) || len > 1024 {
        return Err(Error::new("invalid result"));
    }
    let mut data = vec![0; len as usize];
    memory(&caller)?.read(&caller, ptr as usize, &mut data)?;
    caller.data_mut().result = Some((kind, data));
    Ok(())
}

struct Run {
    store: Store<State>,
    start: TypedFunc<(), ()>,
    paused: Option<Call<()>>,
    slices: u32,
}

fn compile(wasm: &[u8]) -> Result<Module, Error> {
    let mut config = Config::default();
    config.consume_fuel(true);
    Module::new(&Engine::new(&config), wasm)
}

impl Run {
    fn new(module: &Module, code: &[u8]) -> Result<Self, Error> {
        let engine = module.engine();
        let mut linker = Linker::new(engine);
        linker.func_wrap("env", "bd_source_v1", source)?;
        linker.func_wrap("env", "bd_call_v1", request)?;
        linker.func_wrap("env", "bd_result_v1", result)?;
        linker.func_wrap(
            "wasi_snapshot_preview1",
            "proc_exit",
            |status: i32| -> Result<(), Error> { Err(Error::i32_exit(status)) },
        )?;
        let limits = StoreLimitsBuilder::new()
            .memory_size(64 << 20)
            .instances(1)
            .memories(1)
            .tables(1)
            .table_elements(65536)
            .trap_on_grow_failure(true)
            .build();
        let mut store = Store::new(
            engine,
            State {
                limits,
                source: Some(code.to_vec()),
                request: None,
                result: None,
            },
        );
        store.limiter(|state| &mut state.limits);
        store.set_fuel(SLICE)?;
        let instance = linker.instantiate_and_start(&mut store, module)?;
        let start = instance.get_typed_func(&store, "_start")?;
        Ok(Self {
            store,
            start,
            paused: None,
            slices: SLICES,
        })
    }

    fn step(&mut self, reply: &[u8]) -> Result<(i32, Vec<u8>), Error> {
        let store = &mut self.store;
        let next = match self.paused.take() {
            None => self.start.call_resumable(&mut *store, ()),
            Some(Call::HostTrap(call)) => {
                let (mem, ptr, _) = store
                    .data_mut()
                    .request
                    .take()
                    .ok_or_else(|| Error::new("no request"))?;
                if reply.len() > MAX_REPLY {
                    return Err(Error::new("reply too large"));
                }
                mem.write(&mut *store, ptr, reply)?;
                call.resume(&mut *store, &[Val::I32(reply.len() as i32)])
            }
            Some(Call::OutOfFuel(call)) => {
                store.set_fuel(SLICE)?;
                call.resume(&mut *store)
            }
            Some(Call::Finished(())) => return Err(Error::new("closed")),
        };
        let call = match next {
            Err(error) if error.i32_exit_status() == Some(0) => Call::Finished(()),
            other => other?,
        };
        let event = match &call {
            Call::OutOfFuel(_) => {
                self.slices -= 1;
                if self.slices == 0 {
                    return Ok((-2, Vec::new()));
                }
                (0, Vec::new())
            }
            Call::HostTrap(trap) if trap.host_error().i32_exit_status() != Some(0) => {
                let (_, _, data) = store
                    .data_mut()
                    .request
                    .as_mut()
                    .ok_or_else(|| Error::new("guest trap"))?;
                (1, std::mem::take(data))
            }
            _ => store
                .data_mut()
                .result
                .take()
                .ok_or_else(|| Error::new("missing result"))?,
        };
        self.paused = Some(call);
        Ok(event)
    }
}

#[repr(C)]
struct Step {
    kind: i32,
    len: u32,
}

#[no_mangle]
unsafe extern "C" fn bd_script_open(code: *const u8, len: usize) -> *mut Run {
    static MODULE: OnceLock<Option<Module>> = OnceLock::new();
    catch_unwind(|| {
        if !(1..=4096).contains(&len) {
            return None;
        }
        let module = MODULE.get_or_init(|| compile(GUEST).ok()).as_ref()?;
        let run = Run::new(module, slice::from_raw_parts(code, len)).ok()?;
        Some(Box::into_raw(Box::new(run)))
    })
    .ok()
    .flatten()
    .unwrap_or(std::ptr::null_mut())
}

#[no_mangle]
unsafe extern "C" fn bd_script_step(
    run: *mut Run,
    reply: *const u8,
    len: usize,
    out: *mut u8,
    cap: usize,
) -> Step {
    catch_unwind(AssertUnwindSafe(|| {
        let reply = if len == 0 {
            &[]
        } else {
            slice::from_raw_parts(reply, len)
        };
        let (kind, data) = (*run).step(reply).ok()?;
        if data.len() > cap {
            return None;
        }
        out.copy_from_nonoverlapping(data.as_ptr(), data.len());
        Some(Step {
            kind,
            len: data.len() as u32,
        })
    }))
    .ok()
    .flatten()
    .unwrap_or(Step { kind: -1, len: 0 })
}

#[no_mangle]
unsafe extern "C" fn bd_script_close(run: *mut Run) {
    drop(Box::from_raw(run));
}

#[cfg(test)]
mod tests;
