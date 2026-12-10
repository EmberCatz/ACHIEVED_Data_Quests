"""CMaNGOS classic-db as a Classic server has it, as one dump the build scripts read (2026-12-10, the user's ask).

Why: classic-db's `Full_DB/ClassicDB_1_12_1_z2815.sql.gz` is the "Melting Pot v2" release (October 2023, last touched
January 2024). Every fix since ships as SQL scripts that CMaNGOS's InstallFullDB.sh runs on a MySQL server; the build
scripts only parse a dump's INSERT lines, so until now no data addon had any of them (418 update scripts on
2026-12-10). This tool runs them the way InstallFullDB.sh does and writes the result as a dump:

  1. Full_DB (the release), 2. Updates/[0-9]*.sql in order, 3. Updates/Instances/[0-9]*.sql,
  4. the core's world updates (mangos-classic sql/updates/mangos/z*_mangos_*.sql) newer than the revision the
     database names after step 3 (its db_version `required_z...` column), 5. the core's DBC tables
     (sql/base/dbc/original_data, then cmangos_fixes: spell_template and friends), 6. sql/scriptdev2/scriptdev2.sql,
  7. ACID/acid_classic.sql.
  Left out like a default install: utilities/cmangos_custom.sql, locales, dev, ahbot, PlayerBots.

The server is a throwaway: the installed MariaDB's programs with a data folder of their own under
out/classicdb/server (deleted afterwards), on 127.0.0.1 only, port PORT. The MariaDB service already on this PC and
its databases are never touched.

  py -I achieved_classicdb.py            # fetch both repos, build if either moved; prints the dump's path
  py -I achieved_classicdb.py --force    # build even when nothing moved
  py -I achieved_classicdb.py --status   # what the last build used, what upstream has (no fetch of files)

Output: out/classicdb/ClassicDB_current.sql.gz and out/classicdb/current.json ({"db", "core", "built", "dump",
"applied": {step: count}}). The data addons' `--commit` is the classic-db commit (`current()["db"]`).
"""
import gzip
import json
import pathlib
import re
import shutil
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE / "out" / "classicdb"
REPO, CORE = ROOT / "repo", ROOT / "core"
SERVER = ROOT / "server"
DUMP = ROOT / "ClassicDB_current.sql.gz"
STATE = ROOT / "current.json"
RELEASE = ROOT / "ClassicDB_1_12_1_z2815.sql.gz"  # (the release alone: what every build used until 2026-12-10)
DB_URL, CORE_URL = "https://github.com/cmangos/classic-db.git", "https://github.com/cmangos/mangos-classic.git"
BIN = pathlib.Path(r"C:\Program Files\MariaDB 13.0\bin")
PORT = 3399
DB = "classicworld"


def git(*args, cwd=None) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def fetch() -> tuple[str, str]:
    """Both repos at their newest commit (shallow; the core only its sql folder); their commit ids"""
    ROOT.mkdir(parents=True, exist_ok=True)
    if not (REPO / ".git").exists():
        git("clone", "-q", "--depth", "1", DB_URL, str(REPO))
    else:
        git("fetch", "-q", "--depth", "1", "origin", "master", cwd=REPO)
        git("reset", "-q", "--hard", "FETCH_HEAD", cwd=REPO)
    if not (CORE / ".git").exists():
        git("clone", "-q", "--depth", "1", "--filter=blob:none", "--sparse", CORE_URL, str(CORE))
        git("sparse-checkout", "set", "sql", cwd=CORE)
    else:
        git("fetch", "-q", "--depth", "1", "origin", "master", cwd=CORE)
        git("reset", "-q", "--hard", "FETCH_HEAD", cwd=CORE)
    return git("rev-parse", "HEAD", cwd=REPO), git("rev-parse", "HEAD", cwd=CORE)


def upstream() -> tuple[str, str]:
    """The newest commits upstream without fetching any file (git ls-remote)"""
    def head(url):
        return git("ls-remote", url, "refs/heads/master").split()[0]
    return head(DB_URL), head(CORE_URL)


def current() -> dict:
    return json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}


# --------------------------------------------------------------------------------------------- the server
def client(*args, sql: str | None = None, file: pathlib.Path | None = None) -> str:
    cmd = [str(BIN / "mariadb.exe"), "-h127.0.0.1", f"-P{PORT}", "-uroot", "--default-character-set=utf8mb4", *args]
    data = sql.encode("utf-8") if sql is not None else file.read_bytes() if file else None
    r = subprocess.run(cmd, input=data, capture_output=True)
    if r.returncode != 0:
        raise RuntimeError(f"{file.name if file else sql[:80]}: {r.stderr.decode('utf-8', 'replace').strip()}")
    return r.stdout.decode("utf-8", "replace")


def start() -> subprocess.Popen:
    if SERVER.exists():
        shutil.rmtree(SERVER)
    SERVER.mkdir(parents=True)
    subprocess.run([str(BIN / "mariadb-install-db.exe"), f"--datadir={SERVER / 'data'}", f"--port={PORT}"],
                   check=True, capture_output=True)
    proc = subprocess.Popen([str(BIN / "mariadbd.exe"), f"--datadir={SERVER / 'data'}", f"--port={PORT}",
                             "--bind-address=127.0.0.1", "--sql-mode=NO_ENGINE_SUBSTITUTION",
                             "--max-allowed-packet=512M", "--innodb-buffer-pool-size=1G",
                             "--innodb-flush-log-at-trx-commit=0", "--skip-log-bin"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(120):
        try:
            client(sql="SELECT 1")
            return proc
        except RuntimeError:
            if proc.poll() is not None:
                raise RuntimeError("the throwaway MariaDB didn't start (port in use?)")
            time.sleep(0.5)
    proc.kill()
    raise RuntimeError("the throwaway MariaDB didn't answer")


def stop(proc: subprocess.Popen) -> None:
    subprocess.run([str(BIN / "mariadb-admin.exe"), "-h127.0.0.1", f"-P{PORT}", "-uroot", "shutdown"],
                   capture_output=True)
    try:
        proc.wait(60)
    except subprocess.TimeoutExpired:
        proc.kill()
    shutil.rmtree(SERVER, ignore_errors=True)


# --------------------------------------------------------------------------------------------- the steps
def rev(name: str) -> int:
    """'z2839_01_mangos_...' -> 283901 (InstallFullDB.sh's revision number)"""
    m = re.match(r"z(\d+)_(\d+)", name)
    return int(m.group(1) + m.group(2)) if m else 0


def db_rev() -> int:
    cols = client("-N", DB, sql="SHOW COLUMNS FROM db_version")
    return max((rev(c.split("\t")[0][len("required_"):]) for c in cols.splitlines() if c.startswith("required_z")),
               default=0)


def numbered(folder: pathlib.Path) -> list:
    return sorted((f for f in folder.glob("[0-9]*.sql")), key=lambda f: f.name)


def legacy(src: pathlib.Path, dst: pathlib.Path) -> None:
    """mariadb-dump (MariaDB 11+) writes `INSERT INTO `t` VALUES` and then one row per line; every reader in devenv
    (achieved_build_loot.read_dump and the compare scripts) wants mysqldump's layout, the rows on the INSERT line.
    Rows never hold a raw newline (the dump escapes it), so joining the lines up to the closing ";" is exact."""
    with src.open("r", encoding="utf-8", newline="\n") as f, gzip.open(dst, "wt", encoding="utf-8", newline="\n",
                                                                       compresslevel=6) as out:
        parts = None
        for line in f:
            bare = line.rstrip("\r\n")
            if parts is not None:
                parts.append(bare)
                if bare.endswith(";"):
                    out.write("".join(parts) + "\n")
                    parts = None
            elif bare.endswith(" VALUES") and bare.startswith("INSERT INTO `"):
                parts = [bare + " "]
            else:
                out.write(bare + "\n")


def build() -> dict:
    full = REPO / "Full_DB" / "ClassicDB_1_12_1_z2815.sql.gz"
    applied = {}
    proc = start()
    try:
        client(sql=f"CREATE DATABASE {DB} DEFAULT CHARACTER SET utf8mb4")
        raw = ROOT / "full.sql"
        with gzip.open(full, "rb") as src, raw.open("wb") as dst:
            shutil.copyfileobj(src, dst)
        client(DB, file=raw)
        raw.unlink()
        applied["release"] = 1
        for step, files in (("updates", numbered(REPO / "Updates")), ("instances", numbered(REPO / "Updates" / "Instances"))):
            for f in files:
                client(DB, file=f)
            applied[step] = len(files)
        have = db_rev()
        core = sorted((f for f in (CORE / "sql" / "updates" / "mangos").glob("z*_mangos_*.sql") if rev(f.name) > have),
                      key=lambda f: rev(f.name))
        for f in core:
            client(DB, file=f)
        applied["core"] = len(core)
        applied["coreFrom"] = have
        dbc = sorted((CORE / "sql" / "base" / "dbc" / "original_data").glob("*.sql")) \
            + sorted((CORE / "sql" / "base" / "dbc" / "cmangos_fixes").glob("*.sql"))
        for f in dbc:
            client(DB, file=f)
        applied["dbc"] = len(dbc)
        client(DB, file=CORE / "sql" / "scriptdev2" / "scriptdev2.sql")
        client(DB, file=REPO / "ACID" / "acid_classic.sql")
        applied["scriptdev2"] = applied["acid"] = 1
        tmp = ROOT / "dump.sql"
        with tmp.open("wb") as out:
            r = subprocess.run([str(BIN / "mariadb-dump.exe"), "-h127.0.0.1", f"-P{PORT}", "-uroot",
                                "--default-character-set=utf8mb4", "--skip-dump-date", "--single-transaction",
                                "--net-buffer-length=1000000", DB], stdout=out, stderr=subprocess.PIPE)
        if r.returncode != 0:
            raise RuntimeError("mariadb-dump: " + r.stderr.decode("utf-8", "replace"))
        legacy(tmp, DUMP)
        tmp.unlink()
    finally:
        stop(proc)
    return applied


def main() -> None:
    if "--status" in sys.argv:
        print(json.dumps({"built": current(), "upstream": dict(zip(("db", "core"), upstream()))}, indent=1))
        return
    db, core = fetch()
    state = current()
    if "--force" not in sys.argv and state.get("db") == db and state.get("core") == core and DUMP.exists():
        print(f"classic-db {db[:10]} and core {core[:10]} unchanged: {DUMP}")
        return
    started = time.time()
    applied = build()
    state = {"db": db, "core": core, "built": time.strftime("%Y-%m-%d %H:%M"), "dump": DUMP.name, "applied": applied,
             "seconds": round(time.time() - started)}
    STATE.write_text(json.dumps(state, indent=1), encoding="utf-8")
    print(f"classic-db {db[:10]} + core {core[:10]}: {applied} in {state['seconds']} s -> {DUMP}")


if __name__ == "__main__":
    main()
