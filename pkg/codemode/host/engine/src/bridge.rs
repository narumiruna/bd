use super::State;
use wasmi::{Caller, Error, Memory, Store};

pub const CHUNK: usize = 65536;
pub const MAX_SOURCE: u32 = 8 << 20;
pub const MAX_PAYLOAD: u32 = 64 << 20;
pub const CALL: i32 = 1;
pub const READ: i32 = 5;
pub const CLOSED: i32 = 6;
pub const SOURCE: i32 = 7;
pub const TEXT: i32 = 15;
pub const IMAGE: i32 = 16;
pub const CONSOLE: i32 = 17;
pub const EMPTY: i32 = 18;
pub const WAIT: i32 = 19;
pub const SELECT: i32 = 20;
pub const SOURCE_WITH_STATE: i32 = 21;
pub const INITIAL: i32 = 22;
pub const DELTA: i32 = 23;
const MAX_PENDING: usize = 32;

#[repr(C)]
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Frame {
    pub id: u64,
    pub kind: i32,
    pub offset: u32,
    pub total: u32,
    pub len: u32,
}

impl Frame {
    pub fn control(kind: i32) -> Self {
        Self {
            kind,
            ..Self::default()
        }
    }

    fn chunk_len(self) -> u32 {
        (self.total - self.offset).min(CHUNK as u32)
    }

    fn check_input(self, expected: Self, len: usize) -> Result<(), Error> {
        let valid = match self.id {
            0 => {
                matches!(self.kind, SOURCE | SOURCE_WITH_STATE)
                    && (1..=MAX_SOURCE).contains(&self.total)
            }
            u64::MAX => self.kind == INITIAL && (1..=MAX_PAYLOAD).contains(&self.total),
            _ => matches!(self.kind, 8..=10 | 12..=14) && self.total <= MAX_PAYLOAD,
        };
        if !valid
            || self.id != expected.id
            || self.offset != expected.offset
            || self.offset > self.total
            || self.len != self.chunk_len()
            || self.len as usize != len
            || (self.offset != 0 && (self.total != expected.total || self.kind != expected.kind))
        {
            return Err(Error::new("invalid input frame"));
        }
        Ok(())
    }
}

#[derive(Clone, Copy)]
struct Buffer {
    memory: Memory,
    ptr: usize,
}

impl Buffer {
    fn checked(caller: &Caller<State>, ptr: u32, len: u32) -> Result<Self, Error> {
        let memory = caller
            .get_export("memory")
            .and_then(|item| item.into_memory())
            .ok_or_else(|| Error::new("missing memory"))?;
        if ptr
            .checked_add(len)
            .is_none_or(|end| end as usize > memory.data_size(caller))
        {
            return Err(Error::new("invalid buffer"));
        }
        Ok(Self {
            memory,
            ptr: ptr as usize,
        })
    }

    fn destination(caller: &Caller<State>, ptr: u32, cap: u32) -> Result<Self, Error> {
        if cap as usize != CHUNK {
            return Err(Error::new("invalid chunk size"));
        }
        Self::checked(caller, ptr, cap)
    }
}

#[derive(Clone, Copy)]
enum Transfer {
    Input(Buffer),
    Wait,
    Output { frame: Frame, src: Buffer },
}

pub struct Bridge {
    input: Option<Frame>,
    pending: Option<Transfer>,
    last_id: u64,
    outstanding: Vec<(u64, u32)>,
    reserved: u32,
    has_delta: bool,
    pub terminal: bool,
}

impl Bridge {
    pub fn new() -> Self {
        Self {
            input: Some(Frame::default()),
            pending: None,
            last_id: 0,
            outstanding: Vec::new(),
            reserved: 0,
            has_delta: false,
            terminal: false,
        }
    }

    pub fn sending(&self) -> bool {
        matches!(self.pending, Some(Transfer::Output { .. }))
    }

    fn idle(&self) -> bool {
        !self.terminal && self.pending.is_none() && self.input.is_none()
    }

    fn select(&mut self, frame: Frame, data: &[u8]) -> Result<u64, Error> {
        let id = frame.id;
        let expected = Frame {
            id,
            ..Frame::control(SELECT)
        };
        if frame != expected || !data.is_empty() {
            return Err(Error::new("invalid selection"));
        }
        let index = self
            .outstanding
            .iter()
            .position(|&(call, _)| call == id)
            .ok_or_else(|| Error::new("unknown request"))?;
        self.reserved -= self.outstanding.swap_remove(index).1;
        self.pending = None;
        self.input = Some(Frame {
            id,
            ..Frame::default()
        });
        Ok(id)
    }
}

pub fn read(
    mut caller: Caller<State>,
    id: u64,
    offset: u32,
    ptr: u32,
    cap: u32,
) -> Result<u64, Error> {
    let dest = Buffer::destination(&caller, ptr, cap)?;
    let bridge = &mut caller.data_mut().bridge;
    if bridge.pending.is_some()
        || !bridge
            .input
            .is_some_and(|f| f.id == id && f.offset == offset)
    {
        return Err(Error::new("unexpected read"));
    }
    bridge.pending = Some(Transfer::Input(dest));
    Err(Error::new("awaiting input"))
}

pub fn submit(mut caller: Caller<State>, id: u64, ptr: u32, len: u32) -> Result<(), Error> {
    let src = Buffer::checked(&caller, ptr, len)?;
    let bridge = &mut caller.data_mut().bridge;
    if !bridge.idle()
        || bridge.has_delta
        || id == u64::MAX
        || bridge.last_id.checked_add(1) != Some(id)
        || bridge.outstanding.len() >= MAX_PENDING
        || len == 0
        || len > MAX_PAYLOAD - bridge.reserved
    {
        return Err(Error::new("invalid request"));
    }
    bridge.last_id = id;
    bridge.outstanding.push((id, len));
    bridge.reserved += len;
    bridge.pending = Some(Transfer::Output {
        frame: Frame {
            id,
            total: len,
            ..Frame::control(CALL)
        },
        src,
    });
    Err(Error::new("submitting request"))
}

pub fn wait(mut caller: Caller<State>) -> Result<u64, Error> {
    let bridge = &mut caller.data_mut().bridge;
    if !bridge.idle() || bridge.has_delta || bridge.outstanding.is_empty() {
        return Err(Error::new("invalid wait"));
    }
    bridge.pending = Some(Transfer::Wait);
    Err(Error::new("awaiting selection"))
}

pub fn result(mut caller: Caller<State>, kind: i32, ptr: u32, len: u32) -> Result<(), Error> {
    let src = Buffer::checked(&caller, ptr, len)?;
    let bridge = &mut caller.data_mut().bridge;
    if !bridge.idle() || len > MAX_PAYLOAD || (bridge.has_delta && !matches!(kind, 2 | EMPTY)) {
        return Err(Error::new("invalid result"));
    }
    bridge.terminal = match kind {
        DELTA if len != 0 => {
            bridge.has_delta = true;
            false
        }
        TEXT | IMAGE | CONSOLE => false,
        2 | 3 => true,
        4 | EMPTY if len == 0 => true,
        _ => return Err(Error::new("invalid result kind or length")),
    };
    bridge.pending = Some(Transfer::Output {
        frame: Frame {
            total: len,
            ..Frame::control(kind)
        },
        src,
    });
    Err(Error::new("returning result"))
}

pub fn accept(store: &mut Store<State>, frame: Frame, data: &[u8]) -> Result<Option<u64>, Error> {
    let bridge = &mut store.data_mut().bridge;
    if matches!(bridge.pending, Some(Transfer::Wait)) {
        return bridge.select(frame, data).map(Some);
    }
    let Some(Transfer::Input(dest)) = bridge.pending else {
        if frame != Frame::default() || !data.is_empty() {
            return Err(Error::new("unsolicited input"));
        }
        return Ok(None);
    };
    let expected = bridge
        .input
        .ok_or_else(|| Error::new("no input expected"))?;
    frame.check_input(expected, data.len())?;
    dest.memory.write(&mut *store, dest.ptr, data)?;
    let offset = frame.offset + frame.len;
    let bridge = &mut store.data_mut().bridge;
    bridge.pending = None;
    bridge.input = if offset != frame.total {
        Some(Frame { offset, ..frame })
    } else if frame.kind == SOURCE_WITH_STATE {
        Some(Frame {
            id: u64::MAX,
            ..Frame::control(INITIAL)
        })
    } else {
        None
    };
    Ok(Some((frame.kind as u64) << 32 | u64::from(frame.total)))
}

pub fn transfer(store: &mut Store<State>, out: &mut [u8]) -> Result<Frame, Error> {
    let bridge = &store.data().bridge;
    match bridge.pending {
        Some(Transfer::Input(_)) => {
            let next = bridge
                .input
                .ok_or_else(|| Error::new("no input expected"))?;
            Ok(Frame {
                id: next.id,
                offset: next.offset,
                ..Frame::control(READ)
            })
        }
        Some(Transfer::Wait) => Ok(Frame::control(WAIT)),
        Some(Transfer::Output { mut frame, src }) => {
            frame.len = frame.chunk_len();
            src.memory.read(
                &*store,
                src.ptr + frame.offset as usize,
                &mut out[..frame.len as usize],
            )?;
            let offset = frame.offset + frame.len;
            store.data_mut().bridge.pending = (offset != frame.total).then_some(Transfer::Output {
                frame: Frame { offset, ..frame },
                src,
            });
            Ok(frame)
        }
        None => Err(Error::new("guest trap")),
    }
}
