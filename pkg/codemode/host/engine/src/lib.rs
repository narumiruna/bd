mod admission;
mod bridge;

use admission::{Ticket, SLOTS};
use bridge::{Bridge, Frame, CHUNK, CLOSED};
use std::{panic::catch_unwind, panic::AssertUnwindSafe, slice, sync::OnceLock};
use wasmi::{
    errors::{LimiterError, MemoryError, TableError},
    Config, Engine, Error, Linker, Module, ResourceLimiter, Store, StoreLimits, StoreLimitsBuilder,
    TrapCode, TypedFunc, TypedResumableCall as Call, Val,
};

const GUEST: &[u8] = include_bytes!("../../../../../bin/blood-script.wasm");
const MEMORY_LIMIT: usize = 256 << 20;
const SLICE: u64 = 2_000_000;

struct State {
    limits: StoreLimits,
    memory_limit_hit: bool,
    bridge: Bridge,
}

impl ResourceLimiter for State {
    fn memory_growing(
        &mut self,
        current: usize,
        desired: usize,
        maximum: Option<usize>,
    ) -> Result<bool, LimiterError> {
        let result = self.limits.memory_growing(current, desired, maximum);
        self.memory_limit_hit = desired > MEMORY_LIMIT && result.is_err();
        result
    }

    fn memory_grow_failed(&mut self, error: &MemoryError) -> Result<(), LimiterError> {
        match error {
            MemoryError::OutOfFuel { .. } => Ok(()),
            _ => self.limits.memory_grow_failed(error),
        }
    }

    fn table_growing(
        &mut self,
        current: usize,
        desired: usize,
        maximum: Option<usize>,
    ) -> Result<bool, LimiterError> {
        self.limits.table_growing(current, desired, maximum)
    }

    fn table_grow_failed(&mut self, error: &TableError) -> Result<(), LimiterError> {
        match error {
            TableError::OutOfFuel { .. } => Ok(()),
            _ => self.limits.table_grow_failed(error),
        }
    }

    fn instances(&self) -> usize {
        self.limits.instances()
    }

    fn memories(&self) -> usize {
        self.limits.memories()
    }

    fn tables(&self) -> usize {
        self.limits.tables()
    }
}

struct Run {
    store: Store<State>,
    start: TypedFunc<(), ()>,
    paused: Option<Call<()>>,
    closed: bool,
    #[cfg(test)]
    memory: wasmi::Memory,
}

fn compile(wasm: &[u8]) -> Result<Module, Error> {
    let mut config = Config::default();
    config.consume_fuel(true);
    Module::new(&Engine::new(&config), wasm)
}

impl Run {
    fn new(module: &Module) -> Result<Self, Error> {
        let engine = module.engine();
        let mut linker = Linker::new(engine);
        linker.func_wrap("env", "bd_read_v2", bridge::read)?;
        linker.func_wrap("env", "bd_submit_v2", bridge::submit)?;
        linker.func_wrap("env", "bd_wait_v2", bridge::wait)?;
        linker.func_wrap("env", "bd_result_v2", bridge::result)?;
        linker.func_wrap(
            "wasi_snapshot_preview1",
            "proc_exit",
            |status: i32| -> Result<(), Error> { Err(Error::i32_exit(status)) },
        )?;
        let limits = StoreLimitsBuilder::new()
            .memory_size(MEMORY_LIMIT)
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
                memory_limit_hit: false,
                bridge: Bridge::new(),
            },
        );
        store.limiter(|state| state);
        store.set_fuel(SLICE)?;
        let instance = linker.instantiate_and_start(&mut store, module)?;
        let start = instance.get_typed_func(&store, "_start")?;
        Ok(Self {
            #[cfg(test)]
            memory: instance.get_memory(&store, "memory").unwrap(),
            store,
            start,
            paused: None,
            closed: false,
        })
    }

    fn step(&mut self, frame: Frame, data: &[u8], out: &mut [u8]) -> Result<Frame, Error> {
        if self.closed {
            return Err(Error::new("closed"));
        }
        self.closed = true;
        if out.len() != CHUNK {
            return Err(Error::new("invalid step"));
        }
        let event = self.advance(frame, data, out)?;
        self.closed = event.kind == CLOSED;
        Ok(event)
    }

    fn advance(&mut self, frame: Frame, data: &[u8], out: &mut [u8]) -> Result<Frame, Error> {
        let store = &mut self.store;
        let input = bridge::accept(store, frame, data)?;
        if store.data().bridge.sending() {
            return bridge::transfer(store, out);
        }
        let next = match self.paused.take() {
            None => self.start.call_resumable(&mut *store, ()),
            Some(Call::HostTrap(call)) => match input {
                Some(header) => call.resume(&mut *store, &[Val::I64(header as i64)]),
                None => call.resume(&mut *store, &[]),
            },
            Some(Call::OutOfFuel(call)) => {
                store.set_fuel(SLICE.max(call.required_fuel()))?;
                call.resume(&mut *store)
            }
            Some(Call::Finished(())) => return Err(Error::new("closed")),
        };
        let call = match next {
            Err(error) if error.i32_exit_status() == Some(0) => Call::Finished(()),
            other => other?,
        };
        let event = match &call {
            Call::OutOfFuel(_) => Frame::default(),
            Call::HostTrap(trap) if trap.host_error().i32_exit_status() != Some(0) => {
                bridge::transfer(store, out)?
            }
            _ if store.data().bridge.terminal => Frame::control(CLOSED),
            _ => return Err(Error::new("missing result")),
        };
        self.paused = Some(call);
        Ok(event)
    }
}

struct Instance {
    run: Option<Box<Run>>,
    ticket: Ticket<'static>,
}

impl Instance {
    fn admit(&mut self, init: impl FnOnce() -> Option<Run>) -> Option<i32> {
        if !self.ticket.admit()? {
            return Some(0);
        }
        self.run = Some(Box::new(init()?));
        Some(1)
    }
}

#[no_mangle]
extern "C" fn bd_script_open_v2() -> *mut Instance {
    catch_unwind(|| {
        let ticket = Ticket::enqueue(&SLOTS)?;
        Some(Box::into_raw(Box::new(Instance { run: None, ticket })))
    })
    .ok()
    .flatten()
    .unwrap_or(std::ptr::null_mut())
}

#[no_mangle]
unsafe extern "C" fn bd_script_id_v2(instance: *mut Instance) -> u64 {
    instance.as_ref().map_or(0, |vm| vm.ticket.run_id())
}

#[no_mangle]
unsafe extern "C" fn bd_script_admit_v2(instance: *mut Instance) -> i32 {
    static MODULE: OnceLock<Option<Module>> = OnceLock::new();
    catch_unwind(AssertUnwindSafe(|| {
        instance.as_mut()?.admit(|| {
            let module = MODULE.get_or_init(|| compile(GUEST).ok()).as_ref()?;
            Run::new(module).ok()
        })
    }))
    .ok()
    .flatten()
    .unwrap_or(-1)
}

#[no_mangle]
unsafe extern "C" fn bd_script_step_v2(
    instance: *mut Instance,
    frame: *mut Frame,
    data: *const u8,
    len: usize,
    out: *mut u8,
    cap: usize,
) -> i32 {
    catch_unwind(AssertUnwindSafe(|| {
        let run = instance.as_mut()?.run.as_mut()?;
        if frame.is_null()
            || cap != CHUNK
            || len > CHUNK
            || out.is_null()
            || (len != 0 && data.is_null())
        {
            run.closed = true;
            return None;
        }
        let frame = frame.as_mut()?;
        let data = if len == 0 {
            &[]
        } else {
            slice::from_raw_parts(data, len)
        };
        match run.step(*frame, data, slice::from_raw_parts_mut(out, cap)) {
            Ok(event) => {
                *frame = event;
                Some(0)
            }
            Err(error) => match error.as_trap_code() {
                Some(TrapCode::GrowthOperationLimited) if run.store.data().memory_limit_hit => {
                    Some(-2)
                }
                Some(TrapCode::StackOverflow) => Some(-3),
                _ => None,
            },
        }
    }))
    .ok()
    .flatten()
    .unwrap_or(-1)
}

#[no_mangle]
unsafe extern "C" fn bd_script_close_v2(instance: *mut Instance) {
    if !instance.is_null() {
        drop(Box::from_raw(instance));
    }
}

#[cfg(test)]
mod tests;
