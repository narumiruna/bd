use std::{collections::VecDeque, sync::Mutex};

pub static SLOTS: Mutex<Slots> = Mutex::new(Slots::new());

pub struct Slots {
    next: u64,
    active: usize,
    waiting: VecDeque<u64>,
}

impl Slots {
    pub const fn new() -> Self {
        Self {
            next: 0,
            active: 0,
            waiting: VecDeque::new(),
        }
    }
}

pub struct Ticket<'a> {
    slots: &'a Mutex<Slots>,
    id: u64,
    active: bool,
}

impl<'a> Ticket<'a> {
    pub fn enqueue(slots: &'a Mutex<Slots>) -> Option<Self> {
        let mut queue = slots.lock().ok()?;
        let id = queue.next;
        queue.next = id.checked_add(1)?;
        queue.waiting.push_back(id);
        Some(Self {
            slots,
            id,
            active: false,
        })
    }

    pub fn run_id(&self) -> u64 {
        self.id + 1
    }

    pub fn admit(&mut self) -> Option<bool> {
        if self.active {
            return None;
        }
        let mut queue = self.slots.lock().ok()?;
        if queue.active >= 2 || queue.waiting.front() != Some(&self.id) {
            return Some(false);
        }
        queue.waiting.pop_front();
        queue.active += 1;
        self.active = true;
        Some(true)
    }
}

impl Drop for Ticket<'_> {
    fn drop(&mut self) {
        let mut queue = self.slots.lock().unwrap_or_else(|err| err.into_inner());
        if self.active {
            queue.active -= 1;
        } else if let Some(index) = queue.waiting.iter().position(|&id| id == self.id) {
            queue.waiting.remove(index);
        }
    }
}
