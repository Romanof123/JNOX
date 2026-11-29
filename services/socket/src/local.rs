//! Bounded AF_UNIX engine for the EL0 broker. The broker supplies the authenticated
//! caller slot. Every operation is nonblocking; only -EAGAIN is eligible for retry.
pub const CLIENTS: usize = if cfg!(feature = "xwayland-standby") { 6 } else if cfg!(feature = "display-five-active") { 5 } else { 3 };
const OBJECTS: usize = if cfg!(any(feature = "display-five-active", feature = "xwayland-standby")) { 12 } else { 8 };
const FDS: usize = 4;
const STREAM: u8 = 1;
const DGRAM: u8 = 2;
const SEQ: u8 = 5;
pub const RIGHTS: usize = 8;

// One first data byte owns each reference. A ring position stays occupied
// until that byte is consumed or its receiving endpoint is discarded.
#[derive(Clone, Copy)]
struct Attachment {
    escrow: u64,
    socket: usize,
    offset: usize,
}
impl Attachment {
    const EMPTY: Self = Self { escrow: 0, socket: 0, offset: 0 };
}

#[derive(Clone, Copy, PartialEq, Eq)]
struct Name {
    bytes: [u8; 31],
    len: usize,
}
impl Name {
    const EMPTY: Self = Self {
        bytes: [0; 31],
        len: 0,
    };
    fn parse(path: &[u8]) -> Result<Self, i32> {
        if path.len() > 31 {
            return Err(-36);
        }
        if path.is_empty() || path.contains(&0) {
            return Err(-22);
        }
        let mut n = Self::EMPTY;
        n.bytes[..path.len()].copy_from_slice(path);
        n.len = path.len();
        Ok(n)
    }
    fn matches(&self, other: Self) -> bool {
        self.bytes[..self.len] == other.bytes[..other.len]
    }
}

#[derive(Clone, Copy)]
struct Record {
    data: [u8; 32],
    len: usize,
    source: Name,
}
impl Record {
    const EMPTY: Self = Self {
        data: [0; 32],
        len: 0,
        source: Name::EMPTY,
    };
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Link {
    Unconnected,
    Peer(usize),
    Closed(Name),
}
#[derive(Clone, Copy)]
struct Socket {
    kind: u8,
    name: Name,
    bound: bool,
    peer: Link,
    read_open: bool,
    write_open: bool,
    backlog: Option<usize>,
    pending: [usize; 2],
    npending: usize,
    bytes: [u8; 64],
    byte_head: usize,
    nbytes: usize,
    records: [Record; 4],
    rec_head: usize,
    nrecords: usize,
}
impl Socket {
    const EMPTY: Self = Self {
        kind: 0,
        name: Name::EMPTY,
        bound: false,
        peer: Link::Unconnected,
        read_open: true,
        write_open: true,
        backlog: None,
        pending: [0; 2],
        npending: 0,
        bytes: [0; 64],
        byte_head: 0,
        nbytes: 0,
        records: [Record::EMPTY; 4],
        rec_head: 0,
        nrecords: 0,
    };
}

#[derive(Debug, PartialEq, Eq)]
pub struct Received {
    pub count: usize,
    pub full_len: usize,
    pub source: [u8; 31],
    pub source_len: usize,
    pub escrow: u64,
}
impl Received {
    fn new(count: usize, full_len: usize, source: Name) -> Self {
        Self {
            count,
            full_len,
            source: source.bytes,
            source_len: source.len,
            escrow: 0,
        }
    }
}

pub struct Local {
    objects: [Socket; OBJECTS],
    fds: [[Option<usize>; FDS]; CLIENTS],
    rights: [Attachment; RIGHTS],
    #[cfg(feature = "tmpfs")]
    pub(super) x11_writer: Option<usize>,
}
impl Local {
    /// Copy bounded value-only state directly between disjoint private banks.
    pub fn copy_from(&mut self, source: &Self) {
        self.objects.copy_from_slice(&source.objects);
        self.fds.copy_from_slice(&source.fds);
        self.rights = source.rights;
        #[cfg(feature = "tmpfs")]
        { self.x11_writer = source.x11_writer; }
    }

    pub const fn new() -> Self {
        Self {
            objects: [Socket::EMPTY; OBJECTS],
            fds: [[None; FDS]; CLIENTS],
            rights: [Attachment::EMPTY; RIGHTS],
            #[cfg(feature = "tmpfs")]
            x11_writer: None,
        }
    }
    pub fn escrows(&self) -> [u64; RIGHTS] {
        self.rights.map(|right| right.escrow)
    }
    fn clear_rights(&mut self, socket: usize) {
        for right in &mut self.rights {
            if right.socket == socket { *right = Attachment::EMPTY; }
        }
    }
    pub fn require_stream(&self, owner: usize, fd: u8) -> Result<(), i32> {
        if self.objects[self.id(owner, fd)?].kind == STREAM { Ok(()) } else { Err(-95) }
    }
    pub fn unread_bytes(&self, owner: usize, fd: u8) -> Result<usize, i32> {
        let socket = &self.objects[self.id(owner, fd)?];
        if socket.kind != STREAM { return Err(-95); }
        if socket.backlog.is_some() { return Err(-22); }
        Ok(socket.nbytes)
    }
    pub fn address(&self, owner: usize, fd: u8, peer: bool) -> Result<&[u8], i32> {
        let socket = &self.objects[self.id(owner, fd)?];
        let name = if peer {
            match &socket.peer {
                Link::Unconnected => return Err(-107),
                Link::Peer(id) => &self.objects[*id].name,
                Link::Closed(name) => name,
            }
        } else {
            &socket.name
        };
        Ok(&name.bytes[..name.len])
    }
    fn id(&self, owner: usize, fd: u8) -> Result<usize, i32> {
        self.fds
            .get(owner)
            .and_then(|fds| fds.get(fd as usize))
            .copied()
            .flatten()
            .ok_or(-9)
    }
    /// Report the state of the same queues and links used by accept/send/recv.
    pub fn poll_slot(&self, owner: usize, fd: u8, interest: u8) -> u8 {
        const IN: u8 = 1;
        const OUT: u8 = 4;
        const ERR: u8 = 8;
        const HUP: u8 = 16;
        let Ok(id) = self.id(owner, fd) else { return 32 };
        let s = &self.objects[id];
        if s.backlog.is_some() {
            return if s.npending > 0 { interest & IN } else { 0 };
        }
        let mut ready = 0;
        if !s.read_open || s.nbytes > 0 || s.nrecords > 0 { ready |= IN; }
        match s.peer {
            Link::Closed(_) => {
                ready |= HUP;
                ready |= if s.kind == DGRAM { ERR } else { IN };
            }
            Link::Peer(n) => {
                let peer = &self.objects[n];
                if s.kind != DGRAM && !peer.write_open { ready |= IN; }
                if !peer.read_open || !s.write_open { ready |= ERR; }
                if s.kind != DGRAM && !peer.write_open && !peer.read_open { ready |= HUP; }
                let allowed = s.kind != DGRAM || matches!(peer.peer, Link::Unconnected)
                    || peer.peer == Link::Peer(id);
                let capacity = if s.kind == STREAM { peer.nbytes < peer.bytes.len() }
                               else { peer.nrecords < peer.records.len() };
                if allowed && capacity && s.write_open && peer.read_open { ready |= OUT; }
            }
            Link::Unconnected => {}
        }
        ready & (interest | ERR | HUP)
    }
    fn free_fd(&self, owner: usize) -> Result<usize, i32> {
        self.fds
            .get(owner)
            .ok_or(-13)?
            .iter()
            .position(Option::is_none)
            .ok_or(-24)
    }
    fn free_object(&self) -> Result<usize, i32> {
        self.objects.iter().position(|s| s.kind == 0).ok_or(-23)
    }
    fn lookup(&self, name: Name) -> Result<usize, i32> {
        self.objects
            .iter()
            .position(|s| s.bound && s.name.matches(name))
            .ok_or(-2)
    }

    pub fn socket(&mut self, owner: usize, kind: u8) -> Result<u8, i32> {
        if !matches!(kind, STREAM | DGRAM | SEQ) {
            return Err(-94);
        }
        let fd = self.free_fd(owner)?;
        let id = self.free_object()?;
        self.objects[id] = Socket {
            kind,
            ..Socket::EMPTY
        };
        self.fds[owner][fd] = Some(id);
        Ok(fd as u8)
    }
    pub fn bind(&mut self, owner: usize, fd: u8, path: &[u8]) -> Result<(), i32> {
        let id = self.id(owner, fd)?;
        let name = Name::parse(path)?;
        #[cfg(feature = "tmpfs")]
        if let Some(slot) = self.x11_writer {
            if path == b"/tmp/.X11-unix" { return Err(-98); }
            if let Some(child) = path.strip_prefix(b"/tmp/.X11-unix/") {
                if owner != slot { return Err(-13); }
                if child.is_empty() || child == b"." || child == b".." || child.contains(&b'/') {
                    return Err(-22);
                }
            }
        }
        if self.objects[id].bound || self.objects[id].peer != Link::Unconnected {
            return Err(-22);
        }
        if self.lookup(name).is_ok() {
            return Err(-98);
        }
        self.objects[id].name = name;
        self.objects[id].bound = true;
        Ok(())
    }
    pub fn listen(&mut self, owner: usize, fd: u8, backlog: usize) -> Result<(), i32> {
        let id = self.id(owner, fd)?;
        let s = &mut self.objects[id];
        if s.kind == DGRAM {
            return Err(-95);
        }
        if !s.bound || s.peer != Link::Unconnected || backlog == 0 {
            return Err(-22);
        }
        s.backlog = Some(backlog.min(s.pending.len()));
        Ok(())
    }
    pub fn connect(&mut self, owner: usize, fd: u8, path: &[u8]) -> Result<(), i32> {
        let id = self.id(owner, fd)?;
        let remote = self.lookup(Name::parse(path)?)?;
        let kind = self.objects[id].kind;
        if self.objects[remote].kind != kind {
            return Err(-91);
        }
        if kind == DGRAM {
            self.objects[id].peer = Link::Peer(remote);
            return Ok(());
        }
        if self.objects[id].peer != Link::Unconnected || self.objects[id].backlog.is_some() {
            return Err(-106);
        }
        let max = self.objects[remote].backlog.ok_or(-111)?;
        if self.objects[remote].npending >= max {
            return Err(-11);
        }
        let child = self.free_object()?;
        // Reserve the accepted endpoint now: writes before accept use its private queue.
        self.objects[child] = Socket {
            kind,
            name: self.objects[remote].name,
            peer: Link::Peer(id),
            ..Socket::EMPTY
        };
        self.objects[id].peer = Link::Peer(child);
        let listener = &mut self.objects[remote];
        listener.pending[listener.npending] = child;
        listener.npending += 1;
        Ok(())
    }
    pub fn accept(&mut self, owner: usize, fd: u8) -> Result<u8, i32> {
        let id = self.id(owner, fd)?;
        let free = self.free_fd(owner)?;
        let l = &mut self.objects[id];
        if l.backlog.is_none() {
            return Err(-22);
        }
        if l.npending == 0 {
            return Err(-11);
        }
        self.fds[owner][free] = Some(l.pending[0]);
        l.pending.copy_within(1..l.npending, 0);
        l.npending -= 1;
        Ok(free as u8)
    }
    pub fn send(
        &mut self,
        owner: usize,
        fd: u8,
        data: &[u8],
        to: Option<&[u8]>,
    ) -> Result<usize, i32> {
        let id = self.id(owner, fd)?;
        let src = &self.objects[id];
        if !src.write_open {
            return Err(-32);
        }
        if src.kind != STREAM && data.len() > 32 {
            return Err(-90);
        }
        let dst = match to {
            Some(path) if src.kind == DGRAM => self.lookup(Name::parse(path)?)?,
            Some(_) => return Err(-106),
            None => match src.peer {
                Link::Peer(n) => n,
                Link::Closed(_) => return Err(-32),
                Link::Unconnected => return Err(if src.kind == DGRAM { -89 } else { -107 }),
            },
        };
        let name = src.name;
        let kind = src.kind;
        let d = &mut self.objects[dst];
        if kind != d.kind {
            return Err(-91);
        }
        if !d.read_open {
            return Err(-32);
        }
        if kind == DGRAM && !matches!(d.peer, Link::Unconnected) && d.peer != Link::Peer(id) {
            return Err(-1);
        }
        if kind == STREAM {
            let n = data.len().min(d.bytes.len() - d.nbytes);
            if n == 0 && !data.is_empty() {
                return Err(-11);
            }
            for &b in &data[..n] {
                d.bytes[(d.byte_head + d.nbytes) % 64] = b;
                d.nbytes += 1;
            }
            Ok(n)
        } else {
            if d.nrecords == 4 {
                return Err(-11);
            }
            let mut msg = Record {
                len: data.len(),
                source: name,
                ..Record::EMPTY
            };
            msg.data[..data.len()].copy_from_slice(data);
            d.records[(d.rec_head + d.nrecords) % 4] = msg;
            d.nrecords += 1;
            Ok(data.len())
        }
    }
    pub fn send_rights(&mut self, owner: usize, fd: u8, data: &[u8], escrow: u64)
        -> Result<usize, i32>
    {
        self.require_stream(owner, fd)?;
        if data.is_empty() || escrow == 0 { return Err(-22); }
        let src = &self.objects[self.id(owner, fd)?];
        if !src.write_open { return Err(-32); }
        let dst = match src.peer {
            Link::Peer(index) => index,
            Link::Closed(_) => return Err(-32),
            Link::Unconnected => return Err(-107),
        };
        let receiver = &self.objects[dst];
        if !receiver.read_open { return Err(-32); }
        let offset = (receiver.byte_head + receiver.nbytes) % receiver.bytes.len();
        let slot = self.rights.iter().position(|entry| entry.escrow == 0).ok_or(-11)?;
        let n = self.send(owner, fd, data, None)?;
        self.rights[slot] = Attachment { escrow, socket: dst, offset };
        Ok(n)
    }
    pub fn recv(&mut self, owner: usize, fd: u8, out: &mut [u8]) -> Result<Received, i32> {
        let id = self.id(owner, fd)?;
        let s = &self.objects[id];
        if s.kind != DGRAM && s.peer == Link::Unconnected {
            return Err(-107);
        }
        let eof = s.kind != DGRAM
            && match s.peer {
                Link::Closed(_) => true,
                Link::Peer(n) => !self.objects[n].write_open,
                Link::Unconnected => false,
            };
        let s = &mut self.objects[id];
        if !s.read_open {
            return Ok(Received::new(0, 0, Name::EMPTY));
        }
        if s.kind == STREAM {
            if s.nbytes == 0 && !out.is_empty() && !eof {
                return Err(-11);
            }
            let mut n = out.len().min(s.nbytes);
            let mut escrow = 0;
            if n > 0 {
                for right in &mut self.rights {
                    if right.escrow == 0 || right.socket != id { continue; }
                    let distance = (s.bytes.len() + right.offset - s.byte_head) % s.bytes.len();
                    if distance == 0 {
                        escrow = right.escrow;
                        *right = Attachment::EMPTY;
                    } else {
                        n = n.min(distance);
                    }
                }
            }
            for b in &mut out[..n] {
                *b = s.bytes[s.byte_head];
                s.byte_head = (s.byte_head + 1) % 64;
            }
            s.nbytes -= n;
            Ok(Received { escrow, ..Received::new(n, n, Name::EMPTY) })
        } else {
            if s.nrecords == 0 && s.kind == DGRAM && matches!(s.peer, Link::Closed(_)) {
                return Err(-111);
            }
            if s.nrecords == 0 {
                return if eof {
                    Ok(Received::new(0, 0, Name::EMPTY))
                } else {
                    Err(-11)
                };
            }
            let msg = s.records[s.rec_head];
            s.records[s.rec_head] = Record::EMPTY;
            s.rec_head = (s.rec_head + 1) % 4;
            s.nrecords -= 1;
            let n = out.len().min(msg.len);
            out[..n].copy_from_slice(&msg.data[..n]);
            Ok(Received::new(n, msg.len, msg.source))
        }
    }
    pub fn shutdown(&mut self, owner: usize, fd: u8, how: u8) -> Result<(), i32> {
        let id = self.id(owner, fd)?;
        let s = &mut self.objects[id];
        if how > 2 {
            return Err(-22);
        }
        if s.peer == Link::Unconnected {
            return Err(-107);
        }
        if how != 1 {
            s.read_open = false;
            s.nbytes = 0;
            s.nrecords = 0;
        }
        if how != 0 {
            s.write_open = false;
        }
        if how != 1 { self.clear_rights(id); }
        Ok(())
    }
    fn discard(&mut self, id: usize) {
        let name = self.objects[id].name;
        for s in &mut self.objects {
            if s.peer == Link::Peer(id) {
                // The peer object's slot may be reused before this endpoint closes.
                s.peer = Link::Closed(name);
            }
        }
        self.objects[id] = Socket::EMPTY;
        self.clear_rights(id);
    }
    pub fn close(&mut self, owner: usize, fd: u8) -> Result<(), i32> {
        let id = self.id(owner, fd)?;
        self.fds[owner][fd as usize] = None;
        let pending = self.objects[id].pending;
        let n = self.objects[id].npending;
        for &child in &pending[..n] {
            self.discard(child);
        }
        self.discard(id);
        Ok(())
    }
    pub fn exit(&mut self, owner: usize) {
        if owner < CLIENTS {
            for fd in 0..FDS {
                if self.fds[owner][fd].is_some() {
                    let _ = self.close(owner, fd as u8);
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn pair(s: &mut Local, k: u8) -> (u8, u8, u8) {
        let l = s.socket(0, k).unwrap();
        s.bind(0, l, b"/service").unwrap();
        s.listen(0, l, 2).unwrap();
        let c = s.socket(1, k).unwrap();
        s.connect(1, c, b"/service").unwrap();
        (l, c, s.accept(0, l).unwrap())
    }
    #[test]
    fn unread_stream_bytes_are_owner_local_and_survive_peer_close() {
        let mut s = Local::new();
        let (listener, sender, receiver) = pair(&mut s, STREAM);
        assert_eq!(s.unread_bytes(0, listener), Err(-22));
        assert_eq!(s.unread_bytes(1, receiver), Err(-9));
        assert_eq!(s.unread_bytes(1, sender), Ok(0));
        s.send(1, sender, b"abcdef", None).unwrap();
        assert_eq!(s.unread_bytes(0, receiver), Ok(6));
        assert_eq!(s.unread_bytes(0, receiver), Ok(6));
        assert_eq!(s.recv(0, receiver, &mut [0; 2]).unwrap().count, 2);
        s.close(1, sender).unwrap();
        assert_eq!(s.unread_bytes(0, receiver), Ok(4));
        let mut tail = [0; 4];
        s.recv(0, receiver, &mut tail).unwrap();
        assert_eq!(&tail, b"cdef");
        assert_eq!(s.unread_bytes(0, receiver), Ok(0));
        s.close(0, receiver).unwrap();
        assert_eq!(s.unread_bytes(0, receiver), Err(-9));
        for kind in [DGRAM, SEQ] {
            let fd = s.socket(1, kind).unwrap();
            assert_eq!(s.unread_bytes(1, fd), Err(-95));
        }
    }

    #[test]
    fn accepted_names_are_owner_local_and_outlive_peer_disposal() {
        for kind in [STREAM, SEQ] {
            let mut s = Local::new();
            let (listener, client, accepted) = pair(&mut s, kind);
            assert_eq!(s.address(0, listener, false), Ok(&b"/service"[..]));
            assert_eq!(s.address(0, listener, true), Err(-107));
            assert_eq!(s.address(0, accepted, false), Ok(&b"/service"[..]));
            assert_eq!(s.address(0, accepted, true), Ok(&b""[..]));
            assert_eq!(s.address(1, client, false), Ok(&b""[..]));
            assert_eq!(s.address(1, client, true), Ok(&b"/service"[..]));
            assert_eq!(s.address(1, accepted, true), Err(-9));
            assert_eq!(s.address(2, client, false), Err(-9));
            s.close(0, accepted).unwrap();
            let replacement = s.socket(2, kind).unwrap();
            s.bind(2, replacement, b"/replacement").unwrap();
            assert_eq!(s.address(1, client, true), Ok(&b"/service"[..]));
            s.close(0, listener).unwrap();
            assert_eq!(s.recv(1, client, &mut [0;1]).unwrap().count, 0);
            s.exit(1);
            assert_eq!(s.address(1, client, true), Err(-9));
        }
    }

    #[test]
    fn named_peer_survives_exit_and_datagram_reconnect_selects_new_peer() {
        let mut s = Local::new();
        let a = s.socket(0, DGRAM).unwrap();
        let b = s.socket(1, DGRAM).unwrap();
        assert_eq!(s.address(0, a, true), Err(-107));
        s.bind(0, a, b"/A").unwrap();
        s.bind(1, b, b"/B").unwrap();
        s.connect(0, a, b"/B").unwrap();
        s.exit(1);
        let c = s.socket(1, DGRAM).unwrap();
        s.bind(1, c, b"/C").unwrap();
        assert_eq!(s.address(0, a, true), Ok(&b"/B"[..]));
        s.connect(0, a, b"/C").unwrap();
        assert_eq!(s.address(0, a, true), Ok(&b"/C"[..]));
        assert_eq!(s.address(0, a, false), Ok(&b"/A"[..]));
    }

    #[test]
    fn stream_coalesces_splits_partially_writes_and_drains_before_eof() {
        let mut s = Local::new();
        let (_, c, a) = pair(&mut s, STREAM);
        assert_eq!(s.send(2, c, b"x", None), Err(-9));
        assert_eq!(s.send(1, c, b"ab", None), Ok(2));
        assert_eq!(s.send(1, c, &[7; 64], None), Ok(62));
        assert_eq!(s.send(1, c, b"z", None), Err(-11));
        let mut out = [0; 3];
        assert_eq!(s.recv(0, a, &mut out).unwrap().count, 3);
        assert_eq!(out, [b'a', b'b', 7]);
        assert_eq!(s.send(1, c, b"xyz", None), Ok(3));
        s.shutdown(1, c, 1).unwrap();
        assert_eq!(s.send(1, c, b"a", None), Err(-32));
        let mut rest = [0; 64];
        assert_eq!(s.recv(0, a, &mut rest).unwrap().count, 64);
        assert_eq!(&rest[..61], &[7; 61]);
        assert_eq!(&rest[61..], b"xyz");
        assert_eq!(s.recv(0, a, &mut rest).unwrap().count, 0);
        s.send(0, a, b"reply", None).unwrap();
        assert_eq!(s.recv(1, c, &mut rest).unwrap().count, 5);
        s.exit(1);
        assert_eq!(s.send(0, a, b"x", None), Err(-32));
    }

    #[test]
    fn datagrams_preserve_source_truncation_and_old_peer_identity() {
        let mut s = Local::new();
        let a = s.socket(0, DGRAM).unwrap();
        let b = s.socket(1, DGRAM).unwrap();
        s.bind(0, a, b"/a").unwrap();
        s.bind(1, b, b"/b").unwrap();
        s.connect(0, a, b"/b").unwrap();
        s.send(1, b, b"abc", Some(b"/a")).unwrap();
        let mut out = [0; 2];
        let r = s.recv(0, a, &mut out).unwrap();
        assert_eq!((r.count, r.full_len), (2, 3));
        assert_eq!(&r.source[..r.source_len], b"/b");
        assert_eq!(&out, b"ab");
        assert_eq!(s.recv(0, a, &mut out), Err(-11));
        let stranger = s.socket(2, DGRAM).unwrap();
        assert_eq!(s.send(2, stranger, b"x", Some(b"/a")), Err(-1));
        s.exit(1);
        let new = s.socket(2, DGRAM).unwrap();
        s.bind(2, new, b"/b").unwrap();
        assert_eq!(s.send(0, a, b"old", None), Err(-32));
        assert_eq!(s.recv(0, a, &mut out), Err(-111));
        s.connect(0, a, b"/b").unwrap();
        s.send(0, a, b"x", None).unwrap();
        assert_eq!(s.recv(2, new, &mut out).unwrap().count, 1);
    }

    #[test]
    fn seqpacket_capacity_order_and_drain_after_peer_exit() {
        let mut s = Local::new();
        let (_, c, a) = pair(&mut s, SEQ);
        assert_eq!(s.send(1, c, &[0; 33], None), Err(-90));
        for i in 0..4 {
            s.send(1, c, &[i; 8], None).unwrap();
        }
        assert_eq!(s.send(1, c, b"extra", None), Err(-11));
        s.exit(1);
        for i in 0..4 {
            let mut b = [0; 5];
            let r = s.recv(0, a, &mut b).unwrap();
            assert_eq!((r.count, r.full_len, b), (5, 8, [i; 5]));
        }
        assert_eq!(s.recv(0, a, &mut [0; 1]).unwrap().count, 0);
    }

    #[cfg(feature = "display-five-active")]
    #[test]
    fn concurrent_wayland_and_x11_streams_use_authenticated_owner_tables() {
        let mut s = Local::new();
        let display = s.socket(0, STREAM).unwrap();
        s.bind(0, display, b"/wayland-0").unwrap();
        s.listen(0, display, 2).unwrap();
        let x11 = s.socket(1, STREAM).unwrap();
        s.bind(1, x11, b"/tmp/.X11-unix/X0").unwrap();
        s.listen(1, x11, 1).unwrap();
        for (client, server, listener, path) in [
            (1, 0, display, &b"/wayland-0"[..]),
            (2, 0, display, &b"/wayland-0"[..]),
            (4, 1, x11, &b"/tmp/.X11-unix/X0"[..]),
        ] {
            let socket = s.socket(client, STREAM).unwrap();
            s.connect(client, socket, path).unwrap();
            let accepted = s.accept(server, listener).unwrap();
            s.send(client, socket, &[client as u8], None).unwrap();
            let mut byte = [0];
            assert_eq!(s.recv(server, accepted, &mut byte).unwrap().count, 1);
            assert_eq!(byte, [client as u8]);
        }
        s.exit(4);
        assert!(s.require_stream(1, x11).is_ok());
        assert!(s.require_stream(0, display).is_ok());
    }

    #[test]
    fn backlog_object_and_owner_limits_reclaim_on_exit() {
        let mut s = Local::new();
        let l = s.socket(0, STREAM).unwrap();
        assert_eq!(s.bind(0, l, &[1; 32]), Err(-36));
        s.bind(0, l, b"/s").unwrap();
        s.listen(0, l, 2).unwrap();
        let a = s.socket(1, STREAM).unwrap();
        let b = s.socket(1, STREAM).unwrap();
        let c = s.socket(2, STREAM).unwrap();
        for fd in [a, b] {
            s.connect(1, fd, b"/s").unwrap();
        }
        assert_eq!(s.connect(2, c, b"/s"), Err(-11));
        let accepted = s.accept(0, l).unwrap();
        s.connect(2, c, b"/s").unwrap();
        let last = s.socket(1, STREAM).unwrap();
        #[cfg(feature = "display-five-active")]
        for _ in 8..OBJECTS { s.socket(4, STREAM).unwrap(); }
        assert_eq!(s.socket(2, STREAM), Err(-23));
        s.close(1, last).unwrap();
        s.close(0, l).unwrap();
        assert_eq!(s.send(1, b, b"x", None), Err(-32));
        assert_eq!(s.send(2, c, b"x", None), Err(-32));
        assert_eq!(s.send(1, a, b"x", None), Ok(1));
        s.close(0, accepted).unwrap();
        s.exit(0);
        s.exit(1);
        s.exit(2);
        for _ in 0..4 {
            s.socket(1, DGRAM).unwrap();
        }
        assert_eq!(s.socket(1, DGRAM), Err(-24));
    }
}
