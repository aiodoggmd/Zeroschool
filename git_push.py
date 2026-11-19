import os
import re
import subprocess
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

SECRET_RE = re.compile(
    r"(?<![A-Za-z])(?:secret_key|private_key|access_key|api_?key|token|secret|password|passwd|authorization)(?![A-Za-z])"
    r"[\"']?\s*[:=]\s*(?:[\"']?[^\s\"']{9,}|(?:bearer|basic|token)\s+\S{9,})"
    r"|bearer\s+\S{9,}"
    r"|BEGIN\s+[A-Z ]*PRIVATE KEY"
    r"|eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"
    r"|gh[pousr]_[A-Za-z0-9]{16,}"
    r"|github_pat_[A-Za-z0-9_]{20,}"
    r"|(?<![A-Za-z])sk-[A-Za-z0-9_-]{16,}"
    r"|xox[baprs]-[A-Za-z0-9-]{10,}"
    r"|AKIA[0-9A-Z]{16}",
    re.IGNORECASE,
)

BARE_TOKEN_RE = re.compile(r"[A-Za-z0-9+=_.\-]{21,}")
HASH_WORD_RE = re.compile(
    r"(?:[0-9a-fA-F]{24}|[0-9a-fA-F]{32}|[0-9a-fA-F]{40}|[0-9a-fA-F]{56}"
    r"|[0-9a-fA-F]{64}|[0-9a-fA-F]{96}|[0-9a-fA-F]{128}"
    r"|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})"
)
SECRET_WORD_RE = re.compile(
    r"token|secret|password|passwd|api_?key|authorization|credential|bearer|private_?key|access_?key",
    re.IGNORECASE,
)


def is_identifier(word):
    if not re.search(r"[_-]", word):
        return False
    letters = [seg for seg in re.split(r"[_-]", word)
               if len(seg) >= 2 and seg.isalpha()]
    if len(letters) != 1:
        return False
    seg = letters[0]
    return seg == seg.lower() or seg == seg.upper()


def has_bare_token(text):
    for line in text.splitlines():
        word = line.strip()
        if not BARE_TOKEN_RE.fullmatch(word):
            continue
        if HASH_WORD_RE.fullmatch(word):
            continue
        if not re.search(r"[A-Za-z]", word) or not re.search(r"[0-9]", word):
            continue
        if is_identifier(word) and not SECRET_WORD_RE.search(word):
            continue
        return True
    return False

GIT_ENV = dict(os.environ)
GIT_ENV.update({
    "GIT_TERMINAL_PROMPT": "0",
    "GCM_INTERACTIVE": "never",
    "GIT_PAGER": "cat",
    "LC_ALL": "C",
})


def own_error(message, code):
    print(message)
    sys.exit(code)


def git(args, cwd=None):
    return subprocess.run(
        ["git"] + args,
        cwd=cwd,
        env=GIT_ENV,
        shell=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def git_fail(proc):
    sys.stderr.write(proc.stderr or "")
    sys.stderr.write(proc.stdout or "")
    sys.exit(proc.returncode)


def main():
    args = sys.argv[1:]
    if len(args) < 2 or not args[0].strip():
        own_error("Ошибка: нужно сообщение и хотя бы один файл", 2)
    message = args[0]
    paths = args[1:]

    if git(["rev-parse", "--is-inside-work-tree"]).returncode != 0:
        own_error("Ошибка: это не git-репозиторий", 1)

    proc = git(["branch", "--show-current"])
    if proc.returncode != 0:
        git_fail(proc)
    branch = proc.stdout.strip()
    if not branch:
        own_error("Ошибка: нет текущей ветки", 1)

    proc = git(["rev-parse", "--show-toplevel"])
    if proc.returncode != 0:
        git_fail(proc)
    top = os.path.realpath(proc.stdout.strip())

    for path in paths:
        if not os.path.lexists(path):
            own_error("Ошибка: файл не найден: " + path, 1)
        if os.path.islink(path) or not os.path.isfile(path):
            own_error("Ошибка: это не обычный файл: " + path, 1)
        real = os.path.realpath(path)
        if real != top and not real.startswith(top + os.sep):
            own_error("Ошибка: файл вне репозитория: " + path, 1)

    changed = []
    for path in paths:
        proc = git(["status", "--porcelain", "--", path])
        if proc.returncode != 0:
            git_fail(proc)
        if proc.stdout.strip():
            changed.append(path)

    if not changed:
        pushed = False
        if git(["remote", "get-url", "origin"]).returncode != 0:
            ahead = -1
        else:
            proc = git(["fetch", "origin"])
            if proc.returncode != 0:
                git_fail(proc)
            if git(["rev-parse", "--verify", "--quiet", "origin/" + branch]).returncode == 0:
                proc = git(["rev-list", "--count", "origin/" + branch + ".." + branch])
                if proc.returncode != 0:
                    git_fail(proc)
                ahead = int(proc.stdout.strip() or 0)
            else:
                ahead = -1
        if ahead != 0:
            proc = git(["push", "origin", branch])
            if proc.returncode != 0:
                git_fail(proc)
            pushed = True
        print("Нет изменений для коммита")
        if pushed:
            print("Push: ok")
        return

    for path in changed:
        try:
            with open(path, "rb") as handle:
                data = handle.read()
        except OSError:
            own_error("Ошибка: файл не найден: " + path, 1)
        text = data.decode("utf-8", errors="replace")
        if SECRET_RE.search(text) or has_bare_token(text):
            own_error("Ошибка: в файле " + path + " есть секрет, коммит остановлен", 1)

    proc = git(["add", "--"] + changed)
    if proc.returncode != 0:
        git_fail(proc)

    proc = git(["commit", "-m", message, "--"] + changed)
    if proc.returncode != 0:
        git_fail(proc)

    proc = git(["push", "origin", branch])
    if proc.returncode != 0:
        git_fail(proc)

    print("Коммит создан")
    print("Ветка: " + branch)
    print("Push: ok")


if __name__ == "__main__":
    main()
