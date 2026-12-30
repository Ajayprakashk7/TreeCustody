"""Read-only, bounded local checkout identity and byte receipts."""
import argparse
import hashlib
import json
import os
import re
import selectors
import stat
import subprocess
import sys
import time

from . import __version__

MAX_FILES = 10000
MAX_BYTES = 256 * 1024 * 1024
MAX_FILE = 64 * 1024 * 1024
MAX_JSON = 16 * 1024 * 1024
MAX_TIME = 30
VERSION = 1


class Problem(Exception):
    pass


def require(ok, code="invalid-receipt"):
    if not ok:
        raise Problem(code)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def hexid(value, length=64):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{%d}" % length, value) is not None


def object_id(value, length):
    """An actual Git object ID cannot be the reserved null OID."""
    return hexid(value, length) and value != "0" * length


def unique(pairs):
    obj = {}
    for k, v in pairs:
        require(k not in obj)
        obj[k] = v
    return obj


def parts(path):
    require(isinstance(path, bytes) and path and not path.startswith(b"/"), "invalid-path")
    result = path.split(b"/")
    require(all(p not in (b"", b".", b"..") and p.lower() != b".git" and b"\0" not in p for p in result), "invalid-path")
    return result


def path_id(path):
    parts(path)
    return digest(path)


def signature(st):
    return (st.st_dev, st.st_ino, st.st_mode, st.st_nlink, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


class Scanner:
    def __init__(self, args):
        self.args = args
        require(not any(k.startswith("GIT_") for k in os.environ), "inherited-git-environment")
        require(os.path.isabs(args.repo) and os.path.isabs(args.expect_root), "absolute-roots-required")
        self.root = os.path.realpath(os.fsencode(args.repo))
        self.expected = os.path.realpath(os.fsencode(args.expect_root))
        require(os.path.isdir(self.root), "invalid-root")
        require(valid_branch(args.expect_branch), "invalid-expected-branch")
        require(args.expect_branch != "DETACHED" or args.expect_head is not None, "detached-head-required")
        self.env = dict(os.environ, GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1",
                        GIT_ALLOW_PROTOCOL="", GIT_TERMINAL_PROMPT="0", LC_ALL="C")
        self.deadline = time.monotonic() + MAX_TIME
        self.total = 0
        self.fd = None

    def remaining(self):
        left = self.deadline-time.monotonic()
        require(left > 0, "time-limit")
        return left

    def git(self, *args, allowed=(0,)):
        # Only call this method with fixed literal arguments, never user commands.
        # Drain both pipes concurrently and enforce caps before buffering.
        # The child must be reaped on all exceptions, including timeout.
        with subprocess.Popen(["git", "--no-replace-objects", "-C", self.root, "-c", "core.fsmonitor=false",
                               "-c", "core.untrackedCache=false", *args], env=self.env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE) as p:
            out = bytearray()
            stderr_size = 0
            try:
                with selectors.DefaultSelector() as selector:
                    selector.register(p.stdout, selectors.EVENT_READ, True)
                    selector.register(p.stderr, selectors.EVENT_READ, False)
                    while selector.get_map():
                        events = selector.select(self.remaining())
                        require(events, "time-limit")
                        for key, _ in events:
                            chunk = os.read(key.fileobj.fileno(), 65536)
                            if not chunk:
                                selector.unregister(key.fileobj)
                            elif key.data:
                                require(len(out) + len(chunk) <= MAX_JSON, "git-output-limit")
                                out.extend(chunk)
                            else:
                                stderr_size += len(chunk)
                                require(stderr_size <= MAX_JSON, "git-output-limit")
                code = p.wait(timeout=self.remaining())
                require(code in allowed, "git-query-failed")
                return bytes(out), code
            finally:
                if p.poll() is None:
                    p.kill()
                    p.wait()

    @staticmethod
    def line(raw):
        require(raw.endswith(b"\n"), "malformed-git-output")
        return raw[:-1]

    def identity(self):
        root = self.line(self.git("rev-parse", "--show-toplevel")[0])
        directory = self.line(self.git("rev-parse", "--absolute-git-dir")[0])
        common = self.line(self.git("rev-parse", "--path-format=absolute", "--git-common-dir")[0])
        fmt = self.line(self.git("rev-parse", "--show-object-format")[0]).decode("ascii")
        require(fmt in ("sha1", "sha256"), "unsupported-object-format")
        head = self.line(self.git("rev-parse", "--verify", "HEAD")[0]).decode("ascii")
        raw_ref, ref_code = self.git("symbolic-ref", "-q", "HEAD", allowed=(0,1))
        require(ref_code == 0 or not raw_ref, "malformed-head")
        ref = self.line(raw_ref).decode("utf-8", "surrogateescape") if ref_code == 0 else "DETACHED"
        require(valid_branch(ref) and object_id(head, 40 if fmt=="sha1" else 64), "invalid-head")
        # rev-parse --verify HEAD alone can return a nonexistent object or
        # a blob when a ref is damaged. Require a parseable, direct commit
        # (not a peeled tag), ignoring replacement refs. This is not fsck.
        commit = self.line(self.git("rev-parse", "--verify", "HEAD^{commit}")[0]).decode("ascii")
        require(commit == head, "head-not-direct-commit")
        require(ref != "DETACHED" or self.args.expect_branch == "DETACHED", "unexpected-detached-head")
        root, directory, common = map(os.path.realpath, (root,directory,common))
        # A subdirectory is not accepted, even when Git discovers its root.
        require(root == self.root, "not-checkout-root")
        records = self.git("worktree", "list", "--porcelain", "-z")[0].split(b"\0\0")
        matches = []
        for record in records:
            if not record:
                continue
            lines = record.split(b"\0")
            require(lines[0].startswith(b"worktree "), "malformed-worktree-list")
            if os.path.realpath(lines[0][9:]) == root:
                matches.append(lines)
        expected_record = b"detached" if ref == "DETACHED" else b"branch "+os.fsencode(ref)
        require(len(matches) == 1 and b"HEAD "+head.encode() in matches[0]
                and expected_record in matches[0], "unregistered-checkout")
        return {"root": digest(root), "git_dir": digest(directory), "common_dir": digest(common),
                "branch": ref, "head": head, "object_format": fmt}

    def inventory(self, fmt):
        for flag in ("core.sparseCheckout", "core.sparseCheckoutCone", "index.sparse"):
            value, code = self.git("config", "--bool", "--get", flag, allowed=(0,1))
            require(code == 1 or value == b"false\n", "sparse-checkout")
        stage = self.git("ls-files", "--stage", "-z")[0]
        flags = self.git("ls-files", "-v", "-z")[0]
        others = self.git("ls-files", "--others", "--exclude-standard", "-z")[0]
        def records(raw):
            require(not raw or raw.endswith(b"\0"), "malformed-index")
            return raw[:-1].split(b"\0") if raw else []
        staged = {}
        for item in records(stage):
            fields, sep, path = item.partition(b"\t")
            require(sep and path not in staged, "unmerged-or-duplicate-index")
            parts(path)
            data = fields.split(b" ")
            require(len(data)==3 and data[2]==b"0", "unmerged-index")
            mode, oid = data[:2]
            require(mode in (b"100644", b"100755"), "unsupported-index-mode")
            oid = oid.decode("ascii")
            require(object_id(oid,40 if fmt=="sha1" else 64), "invalid-index-oid")
            staged[path] = {"mode": mode.decode(), "oid": oid, "stage": 0}
        seen = set()
        for item in records(flags):
            require(len(item)>2 and item[1:2]==b" " and item[:1]==b"H", "unsupported-index-flags")
            require(item[2:] in staged and item[2:] not in seen, "malformed-index-flags")
            seen.add(item[2:])
        require(seen == set(staged), "index-mismatch")
        # --debug is diagnostic and its format is not a compatibility API.
        # Accept only the observed complete record grammar, exact inventory,
        # and ordinary zero flags. Any extension (including intent-to-add)
        # must fail closed instead of silently looking like a staged blob.
        raw = self.git("ls-files", "--debug", "-z")[0]
        metadata = re.compile(
            rb"  ctime: [0-9]+:[0-9]+\n"
            rb"  mtime: [0-9]+:[0-9]+\n"
            rb"  dev: [0-9]+\tino: [0-9]+\n"
            rb"  uid: [0-9]+\tgid: [0-9]+\n"
            rb"  size: [0-9]+\tflags: ([0-9a-f]+)\n"
        )
        position = 0
        seen_debug = set()
        while position < len(raw):
            end = raw.find(b"\0", position)
            require(end >= 0, "unsupported-index-debug-format")
            path = raw[position:end]
            require(path in staged and path not in seen_debug, "index-debug-mismatch")
            match = metadata.match(raw, end + 1)
            require(match is not None, "unsupported-index-debug-format")
            require(match.group(1) == b"0", "unsupported-index-debug-flags")
            seen_debug.add(path)
            position = match.end()
        require(seen_debug == set(staged), "index-debug-mismatch")
        paths = list(staged)
        for path in records(others):
            parts(path)
            require(path not in staged, "duplicate-path")
            staged[path] = None
            paths.append(path)
        require(len(paths) <= MAX_FILES, "file-count-limit")
        return staged

    def special_scan(self, directory, prefix=b"", depth=0):
        # Git ignores some special files (e.g. FIFOs). Conservatively reject
        # these anywhere in the checkout, including ignored directories.
        require(depth <= 64, "directory-depth-limit")
        with os.scandir(directory) as iterator:
            self.scan_entries(directory, iterator, prefix, depth)

    def scan_entries(self, directory, iterator, prefix, depth):
        for entry in iterator:
            self.remaining()
            name = os.fsencode(entry.name)
            if depth == 0 and name == b".git":
                continue
            self.walk_count += 1
            require(self.walk_count <= MAX_FILES * 4, "directory-entry-limit")
            require(name.lower() != b".git", "nested-repository")
            st = os.stat(name, dir_fd=directory, follow_symlinks=False)
            if stat.S_ISDIR(st.st_mode):
                fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
                try:
                    require(signature(os.fstat(fd)) == signature(st), "directory-changed")
                    self.special_scan(fd, prefix + name + b"/", depth + 1)
                finally:
                    os.close(fd)
            else:
                require(stat.S_ISREG(st.st_mode) and st.st_nlink == 1, "unsupported-working-file")

    def read_path(self, path, tracked):
        components = parts(path)
        fd = os.dup(self.fd)
        try:
            for depth, name in enumerate(components[:-1]):
                try:
                    ancestor = os.stat(name, dir_fd=fd, follow_symlinks=False)
                except FileNotFoundError:
                    require(tracked, "missing-untracked")
                    return None, None
                # A normal directory-to-file working-tree replacement can
                # conceal an indexed descendant. Treat the tracked descendant
                # as absent, and keep the observed ancestor identity for the
                # second pass. Never follow symlinks or accept special files.
                if stat.S_ISREG(ancestor.st_mode):
                    require(tracked and ancestor.st_nlink == 1, "unsupported-working-file")
                    return None, ("blocked-by-file", depth, signature(ancestor))
                require(stat.S_ISDIR(ancestor.st_mode), "unsupported-working-file")
                child = os.open(name, os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW, dir_fd=fd)
                try:
                    require(signature(os.fstat(child)) == signature(ancestor), "directory-changed")
                except BaseException:
                    os.close(child)
                    raise
                os.close(fd)
                fd = child
                # Embedded checkout or worktree .git marker.
                try:
                    os.stat(b".git", dir_fd=fd, follow_symlinks=False)
                except FileNotFoundError:
                    pass
                else:
                    raise Problem("nested-repository")
            try:
                before = os.stat(components[-1], dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                require(tracked, "missing-untracked")
                return None, None
            # In a file-to-directory replacement, the indexed regular
            # file is absent; Git's nonignored descendant paths are inventoried
            # separately. The independent metadata walk still rejects unsafe
            # directory contents, including nested .git markers.
            if stat.S_ISDIR(before.st_mode):
                require(tracked, "unsupported-working-file")
                return None, ("replaced-by-directory", signature(before))
            require(stat.S_ISREG(before.st_mode) and before.st_nlink==1, "unsupported-working-file")
            require(before.st_size <= MAX_FILE, "file-size-limit")
            filefd = os.open(components[-1], os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK, dir_fd=fd)
            try:
                first = os.fstat(filefd)
                require(signature(first)==signature(before), "file-changed-during-scan")
                h = hashlib.sha256()
                size = 0
                while True:
                    self.remaining()
                    data = os.read(filefd, 65536)
                    if not data:
                        break
                    size += len(data)
                    self.total += len(data)
                    require(size <= MAX_FILE and self.total <= MAX_BYTES, "byte-limit")
                    h.update(data)
                end = os.fstat(filefd)
                current = os.stat(components[-1], dir_fd=fd, follow_symlinks=False)
                require(signature(first)==signature(end)==signature(current) and size==first.st_size,
                        "file-changed-during-scan")
                return {"sha256": h.hexdigest(), "size": size, "executable": bool(first.st_mode & 0o111)}, signature(first)
            finally:
                os.close(filefd)
        finally:
            os.close(fd)

    def run(self):
        identity = self.identity()
        head = self.args.expect_head
        require(head is None or hexid(head, len(identity["head"])), "invalid-expected-head")
        mismatch = []
        if self.root != self.expected: mismatch.append("root")
        if self.args.expect_branch != identity["branch"]: mismatch.append("branch")
        if head is not None and head != identity["head"]: mismatch.append("head")
        if mismatch:
            return 1, {"version":VERSION, "status":"mismatch", "mismatch":mismatch}
        self.fd = os.open(self.root, os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:
            rootstat = signature(os.fstat(self.fd))
            self.walk_count = 0
            self.special_scan(self.fd)
            staged = self.inventory(identity["object_format"])
            entries = []
            marks = {}
            physical_paths = set()
            for path, index in sorted(staged.items()):
                working, mark = self.read_path(path, index is not None)
                if working is not None and mark is not None:
                    # Distinct Git paths can resolve to the same inode on
                    # a case-insensitive/normalizing filesystem even when
                    # st_nlink == 1. Refuse the ambiguous receipt.
                    physical_id = mark[:2]
                    require(physical_id not in physical_paths, "aliased-working-path")
                    physical_paths.add(physical_id)
                marks[path] = mark
                row = {"path_id": path_id(path), "index": index, "working": working}
                if self.args.show_paths:
                    row["path"] = os.fsdecode(path)
                entries.append(row)
            # Re-read raw bytes, not just mtimes: bounded second pass catches observed changes.
            self.total = 0
            for row, path in zip(entries, sorted(staged)):
                working, mark = self.read_path(path, staged[path] is not None)
                require(mark == marks[path] and working == row["working"], "file-changed-during-scan")
            self.walk_count = 0
            self.special_scan(self.fd)
            require(staged == self.inventory(identity["object_format"]) and identity == self.identity()
                    and rootstat == signature(os.stat(self.root, follow_symlinks=False)), "checkout-changed-during-scan")
            return 0, {"version":VERSION, "status":"complete", "identity":identity,
                       "entries":entries, "paths_shown":self.args.show_paths}
        finally:
            os.close(self.fd)


def valid_branch(ref):
    return ref == "DETACHED" or valid_ref(ref)


def valid_ref(ref):
    return isinstance(ref,str) and ref.startswith("refs/heads/") and len(ref)>11 and not any(
        x in ref for x in ("..","@{","//","\\","~","^",":","?","*","["," ")) and not any(
        ord(c)<32 or ord(c)==127 for c in ref) and not ref.endswith(("/", ".")) and all(
        not p.startswith(".") and not p.endswith(".lock") for p in ref.split("/"))


def keys(obj, names):
    require(isinstance(obj,dict) and set(obj)==set(names))


def receipt(path):
    # Reject special files before opening, and verify the exact descriptor
    # after opening. NONBLOCK prevents a FIFO swap from hanging the process.
    before = os.stat(path, follow_symlinks=False)
    require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1
            and before.st_size <= MAX_JSON, "unsupported-receipt-file")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        first = os.fstat(fd)
        require(stat.S_ISREG(first.st_mode) and signature(first) == signature(before),
                "receipt-changed-during-read")
        chunks = []
        total = 0
        while total <= MAX_JSON:
            chunk = os.read(fd, min(65536, MAX_JSON + 1 - total))
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        last = os.fstat(fd)
        current = os.stat(path, follow_symlinks=False)
        require(signature(first) == signature(last) == signature(current)
                and total == first.st_size and total <= MAX_JSON, "receipt-changed-during-read")
        raw = b"".join(chunks)
    finally:
        os.close(fd)
    require(len(raw)<=MAX_JSON)
    obj=json.loads(raw, object_pairs_hook=unique)
    keys(obj, ("version","status","identity","entries","paths_shown"))
    require(type(obj["version"]) is int and obj["version"]==VERSION and obj["status"]=="complete"
            and type(obj["paths_shown"]) is bool)
    identity=obj["identity"]
    keys(identity, ("root","git_dir","common_dir","branch","head","object_format"))
    require(identity["object_format"] in ("sha1","sha256") and valid_branch(identity["branch"]))
    length=40 if identity["object_format"]=="sha1" else 64
    require(object_id(identity["head"],length) and all(hexid(identity[k]) for k in ("root","git_dir","common_dir")))
    require(isinstance(obj["entries"],list) and len(obj["entries"])<=MAX_FILES)
    entries={}
    represented_bytes = 0
    for row in obj["entries"]:
        keys(row, ("path_id","index","working","path") if obj["paths_shown"] else ("path_id","index","working"))
        pid=row["path_id"]
        require(hexid(pid) and pid not in entries)
        if obj["paths_shown"]:
            require(isinstance(row["path"],str) and path_id(os.fsencode(row["path"]))==pid)
        index=row["index"]
        work=row["working"]
        require(index is not None or work is not None)
        if index is not None:
            keys(index, ("mode","oid","stage"))
            require(index["mode"] in ("100644","100755") and object_id(index["oid"],length)
                    and type(index["stage"]) is int and index["stage"]==0)
        if work is not None:
            keys(work, ("sha256","size","executable"))
            require(hexid(work["sha256"]) and type(work["size"]) is int and 0<=work["size"]<=MAX_FILE
                    and type(work["executable"]) is bool)
            represented_bytes += work["size"]
            require(represented_bytes <= MAX_BYTES)
        entries[pid]=(index,work)
    return identity, entries


def compare(args):
    a, x=receipt(args.before)
    b, y=receipt(args.after)
    changes=[]
    identity=[k for k in sorted(a) if a[k]!=b[k]]
    for pid in sorted(x.keys()|y.keys()):
        if pid not in x or pid not in y:
            changes.append({"path_id":pid,"changes":["added" if pid not in x else "removed"]})
        else:
            fields=[]
            if x[pid][0]!=y[pid][0]: fields.append("index")
            w1,w2=x[pid][1],y[pid][1]
            if (w1 is None)!=(w2 is None): fields.append("presence")
            elif w1 is not None:
                if (w1["sha256"],w1["size"])!=(w2["sha256"],w2["size"]): fields.append("content")
                if w1["executable"]!=w2["executable"]: fields.append("executable")
            if fields: changes.append({"path_id":pid,"changes":fields})
    changed=bool(identity or changes)
    return int(changed), {"version":VERSION,"status":"changed" if changed else "unchanged",
                          "identity_changes":identity,"path_changes":changes}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=f"TreeCustody {__version__}")
    sub=parser.add_subparsers(dest="command",required=True)
    snap=sub.add_parser("snapshot")
    for arg in ("repo","expect-root","expect-branch"):
        snap.add_argument("--"+arg,required=True)
    snap.add_argument("--expect-head")
    snap.add_argument("--show-paths",action="store_true")
    cmp=sub.add_parser("compare")
    cmp.add_argument("before")
    cmp.add_argument("after")
    cmp.add_argument("--json",action="store_true",help="JSON output (also the default)")
    args=parser.parse_args()
    try:
        code, output=Scanner(args).run() if args.command=="snapshot" else compare(args)
    except Problem as exc:
        code,output=2,{"version":VERSION,"status":"incomplete","error":str(exc)}
    except (OSError, ValueError, TypeError, UnicodeError, subprocess.SubprocessError, RecursionError):
        code,output=2,{"version":VERSION,"status":"incomplete","error":"local-query-or-validation-failed"}
    # Never issue a complete receipt that our own parser would reject.
    raw = json.dumps(output, ensure_ascii=True, sort_keys=True, separators=(",",":"))
    if len(raw) + 1 > MAX_JSON:
        code = 2
        raw = '{"error":"output-limit","status":"incomplete","version":%d}' % VERSION
    print(raw)
    return code


if __name__=="__main__":
    sys.exit(main())
