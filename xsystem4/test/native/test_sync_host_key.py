#!/usr/bin/env python3
"""SFTP host keys: trusted on first use, refused when they change (cmake/sync/sync_hostkey.c)."""
from pathlib import Path
import os
import shutil
import socket
import subprocess
import tempfile
import time
import unittest

SYNC_DIR = Path(__file__).resolve().parents[3] / "cmake/sync"
SSHD = shutil.which("sshd") or shutil.which("sshd", path="/usr/sbin:/usr/local/sbin")

RULES = r"""
#include "sync_internal.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <time.h>

static time_t now = 1000000;
time_t time(time_t *out) { if (out) *out = now; return now; } /* overrides libc's */

#define OLD "SHA256:AAAA"
#define NEW "SHA256:BBBB"
#define OTHER "SHA256:CCCC"
static char err[160];
static AliceSyncResult key(const char *host, int port, const char *fp, bool user_test)
{
    err[0] = '\0';
    return alice_sync_check_host_key(host, port, "ssh-ed25519", fp, user_test, err, sizeof(err));
}

int main(int argc, char **argv)
{
    assert(argc == 3);
    char type[ALICE_SYNC_HOSTKEY_TYPE_SIZE];

    /* Without a file nothing is remembered, so nothing can be refused. */
    assert(key("nas", 22, OLD, false) == ALICE_SYNC_OK && key("nas", 22, NEW, false) == ALICE_SYNC_OK);

    alice_sync_set_known_hosts_file(argv[1]);
    assert(!alice_sync_known_host_type("nas", 22, type));
    assert(key("nas", 22, OLD, false) == ALICE_SYNC_OK);
    assert(key("NAS", 22, OLD, false) == ALICE_SYNC_OK);
    assert(alice_sync_known_host_type("nas", 22, type) && !strcmp(type, "ssh-ed25519"));
    assert(key("nas", 2222, NEW, false) == ALICE_SYNC_OK); /* another port is another server */

    /* Syncing never accepts a changed key, however often it runs. */
    for (int i = 0; i < 3; i++) {
        assert(key("nas", 22, NEW, false) == ALICE_SYNC_ERR_HOST_KEY);
        assert(strstr(err, NEW) && strstr(err, "connection test"));
    }
    /* The test shows the key first; a sync in between does not confirm it, nor does another key. */
    assert(key("nas", 22, NEW, true) == ALICE_SYNC_ERR_HOST_KEY && strstr(err, "test again"));
    assert(key("nas", 22, NEW, false) == ALICE_SYNC_ERR_HOST_KEY);
    assert(key("nas", 22, OTHER, true) == ALICE_SYNC_ERR_HOST_KEY);
    assert(key("nas", 22, NEW, true) == ALICE_SYNC_ERR_HOST_KEY);
    now += 301; /* too long ago */
    assert(key("nas", 22, NEW, true) == ALICE_SYNC_ERR_HOST_KEY);
    now += 299;
    assert(key("nas", 22, NEW, true) == ALICE_SYNC_OK);
    assert(key("nas", 22, NEW, false) == ALICE_SYNC_OK);
    assert(key("nas", 22, OLD, false) == ALICE_SYNC_ERR_HOST_KEY);
    assert(key("nas", 2222, NEW, false) == ALICE_SYNC_OK); /* the other entries are kept */

    /* A file that cannot be written must not stop the sync. */
    alice_sync_set_known_hosts_file(argv[2]);
    assert(key("nas", 22, OLD, false) == ALICE_SYNC_OK && key("nas", 22, NEW, false) == ALICE_SYNC_OK);

    /* The longest key text still fits the 160 characters the hub shows. */
    alice_sync_set_known_hosts_file(argv[1]);
    char fp[] = "SHA256:0123456789012345678901234567890123456789012";
    assert(key("nas", 22, fp, false) == ALICE_SYNC_ERR_HOST_KEY && strlen(err) < sizeof(err) - 1);
    assert(key("nas", 22, fp, true) == ALICE_SYNC_ERR_HOST_KEY && strlen(err) < sizeof(err) - 1);
    puts("OK");
    return 0;
}
"""

CLIENT = r"""
#include "sync_transport.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int main(int argc, char **argv)
{
    static char key[ALICE_SYNC_KEY_SIZE];
    FILE *fp = fopen(argv[2], "rb");
    if (argc < 5 || !fp || !fread(key, 1, sizeof(key) - 1, fp))
        return 1;
    fclose(fp);
    alice_sync_set_known_hosts_file(argv[3]);
    AliceSyncEndpoint ep;
    alice_sync_endpoint_init(&ep, ALICE_SYNC_PROTO_SFTP, argv[1], getenv("USER"), "", "", "", key, false, 10000);
    for (int i = 4; i < argc; i++) {
        char err[ALICE_SYNC_ERR_SIZE] = "";
        int rc = 0;
        if (!strcmp(argv[i], "test")) {
            rc = alice_sync_test(&ep, NULL, NULL, err, sizeof(err));
        } else {
            AliceSyncSession *sess = alice_sync_session_open_params(ALICE_SYNC_PROTO_SFTP, argv[1], getenv("USER"),
                "", "", "", key, false, 10000, NULL, NULL, &rc, err, sizeof(err));
            alice_sync_session_close(sess);
        }
        printf("%s %d %s\n", argv[i], rc, err);
    }
    return 0;
}
"""


class HostKeyRuleTests(unittest.TestCase):
    def test_first_use_change_and_confirmation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            (tmp / "rules.c").write_text(RULES, encoding="utf-8")
            subprocess.run(
                ["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-fsanitize=address,undefined", f"-I{SYNC_DIR}",
                 str(tmp / "rules.c"), str(SYNC_DIR / "sync_hostkey.c"), str(SYNC_DIR / "sync_common.c"),
                 "-lpthread", "-o", str(tmp / "rules")],
                check=True,
            )
            known = tmp / "已知主机"
            run = subprocess.run([str(tmp / "rules"), str(known), str(tmp / "missing/known")],
                                 capture_output=True, text=True)
            self.assertEqual((run.returncode, run.stdout.strip()), (0, "OK"), run.stderr)
            self.assertEqual(known.read_text(encoding="utf-8").splitlines(),
                             ["nas 2222 ssh-ed25519 SHA256:BBBB", "nas 22 ssh-ed25519 SHA256:BBBB"])
            self.assertEqual([p.name for p in tmp.iterdir() if p.suffix == ".tmp"], [])


@unittest.skipUnless(SSHD and shutil.which("ssh-keygen") and shutil.which("pkg-config")
                     and subprocess.run(["pkg-config", "--exists", "libssh2 >= 1.9"]).returncode == 0,
                     "OpenSSH server or libssh2 not available")
class SftpServerTests(unittest.TestCase):
    """The same against a real OpenSSH server."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        flags = subprocess.check_output(["pkg-config", "--cflags", "--libs", "libssh2"], text=True).split()
        (self.tmp / "client.c").write_text(CLIENT, encoding="utf-8")
        subprocess.run(
            ["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-DALICEHUB_SYNC_HAS_SFTP=1", f"-I{SYNC_DIR}",
             str(self.tmp / "client.c"), *(str(SYNC_DIR / f"sync_{name}.c") for name in ("hostkey", "common", "sftp")),
             *flags, "-lpthread", "-o", str(self.tmp / "client")],
            check=True,
        )
        self.keygen("user", "rsa")
        shutil.copyfile(self.tmp / "user.pub", self.tmp / "authorized")
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        self.server: subprocess.Popen | None = None
        self.addCleanup(self.stop)

    def keygen(self, name: str, kind: str) -> str:
        path = self.tmp / name
        subprocess.run(["ssh-keygen", "-q", "-t", kind, "-m", "PEM", "-N", "", "-f", str(path)], check=True)
        return subprocess.check_output(["ssh-keygen", "-l", "-f", f"{path}.pub"], text=True).split()[1]

    def stop(self) -> None:
        if self.server:
            self.server.terminate()
            self.server.wait()
            self.server = None

    def serve(self, *host_keys: str) -> None:
        self.stop()
        config = self.tmp / "sshd_config"
        config.write_text(
            f"Port {self.port}\nListenAddress 127.0.0.1\nAuthorizedKeysFile {self.tmp / 'authorized'}\n"
            "StrictModes no\nPermitRootLogin yes\nUsePAM no\nPidFile none\nSubsystem sftp internal-sftp\n"
            + "".join(f"HostKey {self.tmp / key}\n" for key in host_keys),
            encoding="utf-8",
        )
        if os.geteuid() == 0:
            Path("/run/sshd").mkdir(exist_ok=True)
        with open(self.tmp / "sshd.log", "wb") as log:
            self.server = subprocess.Popen([SSHD, "-D", "-e", "-f", str(config)], stderr=log)
        for _ in range(200):
            with socket.socket() as probe:
                if probe.connect_ex(("127.0.0.1", self.port)) == 0:
                    return
            self.assertIsNone(self.server.poll(), (self.tmp / "sshd.log").read_text(errors="replace"))
            time.sleep(0.05)
        self.fail("sshd did not start")

    def client(self, *steps: str) -> list[tuple[str, int, str]]:
        import getpass
        run = subprocess.run(
            [str(self.tmp / "client"), f"sftp://127.0.0.1:{self.port}", str(self.tmp / "user"),
             str(self.tmp / "known"), *steps],
            capture_output=True, text=True, timeout=60, env={**os.environ, "USER": getpass.getuser()},
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        rows = [line.split(" ", 2) for line in run.stdout.splitlines()]
        return [(step, int(rc), text.strip()) for step, rc, text in rows]

    def test_a_replaced_server_is_refused_until_the_user_confirms_it(self) -> None:
        first = self.keygen("first", "ed25519")
        second = self.keygen("second", "ed25519")
        self.keygen("first_rsa", "rsa")

        self.serve("first_rsa")
        rsa = self.client("sync")
        self.assertEqual(rsa[0][1], 0, rsa)
        # The server gains a key of a preferred kind: the known one is asked for, so nothing changed.
        self.serve("first", "first_rsa")
        self.assertEqual(self.client("sync")[0][1], 0)
        (self.tmp / "known").unlink()

        self.serve("first")
        self.assertEqual([rc for _, rc, _ in self.client("sync", "test", "sync")], [0, 0, 0])
        self.assertEqual((self.tmp / "known").read_text().split()[3], first)

        self.serve("second")
        rows = self.client("sync", "test", "sync", "test", "sync")
        self.assertEqual([rc for _, rc, _ in rows], [-9, -9, -9, 0, 0], rows)
        for _, rc, text in rows[:3]:
            self.assertIn(second, text)
        # The refused connections must not have reached authentication.
        log = (self.tmp / "sshd.log").read_text(errors="replace")
        self.assertEqual(log.count("Accepted publickey"), 2, log)


if __name__ == "__main__":
    unittest.main()
