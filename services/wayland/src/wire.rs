use crate::platform;

pub const MAX_MESSAGE: usize = 4096;
pub struct Reader<'a>(&'a [u8]);
impl<'a> Reader<'a> {
    pub fn new(bytes: &'a [u8]) -> Self {
        Self(bytes)
    }
    fn take(&mut self, n: usize) -> Result<&'a [u8], ()> {
        let (head, tail) = self.0.split_at_checked(n).ok_or(())?;
        self.0 = tail;
        Ok(head)
    }
    pub fn u(&mut self) -> Result<u32, ()> {
        Ok(u32::from_ne_bytes(self.take(4)?.try_into().unwrap()))
    }
    pub fn i(&mut self) -> Result<i32, ()> {
        Ok(self.u()? as i32)
    }
    pub fn string(&mut self) -> Result<&'a str, ()> {
        let n = self.u()? as usize;
        if n == 0 || n > MAX_MESSAGE {
            return Err(());
        }
        let field = &self.take(n.next_multiple_of(4))?[..n];
        if field[n - 1] != 0 || field[..n - 1].contains(&0) {
            return Err(());
        }
        core::str::from_utf8(&field[..n - 1]).map_err(|_| ())
    }
    pub fn end(&self) -> Result<(), ()> {
        if self.0.is_empty() {
            Ok(())
        } else {
            Err(())
        }
    }
}

pub struct In {
    bytes: [u8; MAX_MESSAGE],
    len: usize,
    fds: [i32; 8],
    count: usize,
}
impl In {
    pub const fn new() -> Self {
        Self {
            bytes: [0; MAX_MESSAGE],
            len: 0,
            fds: [-1; 8],
            count: 0,
        }
    }
    pub fn receive(&mut self, fd: i32) -> Result<usize, i32> {
        if self.len == MAX_MESSAGE {
            return Err(-90);
        }
        let mut rights = [-1; 8];
        let (bytes, count) = platform::recv(fd, &mut self.bytes[self.len..], &mut rights)?;
        if bytes != 0 {
            crate::observe::wire(
                fd,
                1,
                &self.bytes[self.len..self.len + bytes],
                &rights[..count],
            );
        }
        if count > self.fds.len() - self.count {
            for &right in &rights[..count] {
                platform::close(right);
            }
            return Err(-24);
        }
        self.fds[self.count..self.count + count].copy_from_slice(&rights[..count]);
        self.count += count;
        self.len += bytes;
        Ok(bytes)
    }
    pub fn header(&self) -> Result<Option<(u32, u16, usize)>, ()> {
        if self.len < 8 {
            return Ok(None);
        }
        let mut r = Reader::new(&self.bytes[..8]);
        let obj = r.u()?;
        let word = r.u()?;
        let size = (word >> 16) as usize;
        if obj == 0 || !(8..=MAX_MESSAGE).contains(&size) || size % 4 != 0 {
            return Err(());
        }
        Ok((self.len >= size).then_some((obj, word as u16, size)))
    }
    pub fn pop_fd(&mut self) -> Option<i32> {
        if self.count == 0 {
            return None;
        }
        let fd = self.fds[0];
        self.fds.copy_within(1..self.count, 0);
        self.count -= 1;
        Some(fd)
    }
    pub fn consume(&mut self, size: usize, dst: &mut [u8]) {
        dst.copy_from_slice(&self.bytes[8..size]);
        self.bytes.copy_within(size..self.len, 0);
        self.len -= size;
    }
    pub fn clear(&mut self) {
        while let Some(fd) = self.pop_fd() {
            platform::close(fd);
        }
        self.len = 0;
    }
}

#[derive(Copy, Clone)]
struct Marker {
    offset: usize,
    fd: i32,
}
#[derive(Clone, Copy, Default)]
struct Focus {
    start: usize,
    end: usize,
    ticket: u64,
}

// A compositor has one dispatcher. Tickets order focus messages across its
// sockets independently of client-visible serial wrap and resource counts.
static NEXT_FOCUS: core::sync::atomic::AtomicU64 = core::sync::atomic::AtomicU64::new(1);

pub struct Out {
    #[cfg(feature = "input-diagnostics")]
    press_end: Option<usize>,
    focus: [Focus; 64],
    focuses: usize,
    bytes: [u8; 8192],
    len: usize,
    markers: [Marker; 8],
    count: usize,
}
impl Out {
    pub const fn new() -> Self {
        Self {
            #[cfg(feature = "input-diagnostics")]
            press_end: None,
            focus: [Focus { start: 0, end: 0, ticket: 0 }; 64],
            focuses: 0,
            bytes: [0; 8192],
            len: 0,
            markers: [Marker { offset: 0, fd: -1 }; 8],
            count: 0,
        }
    }
    pub fn event(&mut self, id: u32, op: u16, body: &[u8]) -> Result<(), ()> {
        let size = body.len() + 8;
        if size % 4 != 0 || size > self.bytes.len() - self.len {
            return Err(());
        }
        let tail = &mut self.bytes[self.len..self.len + size];
        tail[..4].copy_from_slice(&id.to_ne_bytes());
        tail[4..8].copy_from_slice(&(((size as u32) << 16) | u32::from(op)).to_ne_bytes());
        tail[8..].copy_from_slice(body);
        self.len += size;
        Ok(())
    }
    pub fn event_fd(&mut self, id: u32, op: u16, body: &[u8], fd: i32) -> Result<(), ()> {
        let offset = self.len;
        if self.count == self.markers.len() || self.event(id, op, body).is_err() {
            platform::close(fd);
            return Err(());
        }
        self.markers[self.count] = Marker { offset, fd };
        self.count += 1;
        Ok(())
    }
    pub fn words(&mut self, id: u32, op: u16, words: &[u32]) -> Result<(), ()> {
        let mut body = [0; 32];
        if words.len() > body.len() / 4 {
            return Err(());
        }
        for (dst, word) in body.chunks_exact_mut(4).zip(words) {
            dst.copy_from_slice(&word.to_ne_bytes());
        }
        self.event(id, op, &body[..4 * words.len()])
    }
    pub fn focus_words(&mut self, id: u32, op: u16, words: &[u32]) -> Result<(), ()> {
        if self.focuses == self.focus.len() { return Err(()); }
        let start = self.len;
        self.words(id, op, words)?;
        let ticket = NEXT_FOCUS.fetch_add(1, core::sync::atomic::Ordering::Relaxed);
        self.focus[self.focuses] = Focus { start, end: self.len, ticket };
        self.focuses += 1;
        Ok(())
    }
    pub fn first_focus(&self) -> Option<u64> {
        (self.focuses != 0).then(|| self.focus[0].ticket)
    }
    fn send_limit(&self, peer: Option<u64>) -> usize {
        peer.and_then(|ticket| self.focus[..self.focuses].iter().find(|f| f.ticket > ticket))
            .map_or(self.len, |f| f.start)
    }
    fn advance_focus(&mut self, sent: usize) {
        let completed = self.focus[..self.focuses].partition_point(|f| f.end <= sent);
        self.focus.copy_within(completed..self.focuses, 0);
        self.focuses -= completed;
        for f in &mut self.focus[..self.focuses] {
            f.start = f.start.saturating_sub(sent);
            f.end -= sent;
        }
    }
    pub fn is_empty(&self) -> bool {
        self.len == 0
    }
    #[cfg(feature = "input-diagnostics")]
    pub fn mark_press(&mut self) {
        self.press_end = Some(self.len);
        crate::input_trace::line(b"JNOX INPUT ENQUEUED\n");
    }
    pub fn flush(&mut self, sock: i32, peer: Option<u64>) -> Result<bool, i32> {
        let limit = self.send_limit(peer);
        if limit == 0 {
            return Ok(false);
        }
        let attached = self.count != 0 && self.markers[0].offset == 0;
        let next = usize::from(attached);
        let n = limit.min(if next < self.count {
            self.markers[next].offset
        } else {
            self.len
        });
        let fd = attached.then(|| self.markers[0].fd);
        let sent = platform::send(sock, &self.bytes[..n], fd)?;
        if sent == 0 || sent > n {
            return Err(-32);
        }
        #[cfg(feature = "input-diagnostics")]
        if let Some(end) = self.press_end {
            self.press_end = if sent >= end {
                crate::input_trace::line(b"JNOX INPUT FLUSHED\n");
                None
            } else {
                Some(end - sent)
            };
        }
        crate::observe::wire(sock, 2, &self.bytes[..sent], fd.as_slice());
        if let Some(fd) = fd {
            platform::close(fd);
            self.markers.copy_within(1..self.count, 0);
            self.count -= 1;
        }
        for m in &mut self.markers[..self.count] {
            m.offset -= sent;
        }
        self.advance_focus(sent);
        self.bytes.copy_within(sent..self.len, 0);
        self.len -= sent;
        Ok(true)
    }
    pub fn clear(&mut self) {
        for m in &self.markers[..self.count] {
            platform::close(m.fd);
        }
        self.count = 0;
        self.focuses = 0;
        self.len = 0;
        #[cfg(feature = "input-diagnostics")]
        { self.press_end = None; }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn partial_leave_keeps_enter_blocked_through_last_byte() {
        let mut earlier = Out::new();
        let mut later = Out::new();
        earlier.focus_words(3, 2, &[u32::MAX, 8]).unwrap();
        later.focus_words(3, 1, &[1, 8, 0]).unwrap();
        assert_eq!(later.send_limit(earlier.first_focus()), 0);
        earlier.advance_focus(15);
        assert_eq!(later.send_limit(earlier.first_focus()), 0);
        earlier.advance_focus(1);
        assert_eq!(later.send_limit(earlier.first_focus()), 20);
    }
}

pub fn with_string(dst: &mut [u8], text: &[u8]) -> usize {
    let n = text.len() + 1;
    let end = 4 + n.next_multiple_of(4);
    dst[..end].fill(0);
    dst[..4].copy_from_slice(&(n as u32).to_ne_bytes());
    dst[4..4 + text.len()].copy_from_slice(text);
    end
}
