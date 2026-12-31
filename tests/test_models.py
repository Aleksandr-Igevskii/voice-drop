"""Модели: состояние, скачивание с докачкой, проверка хеша, удаление (в том числе из кэша Hugging Face)."""
import hashlib
import os
import threading
import urllib.error

import pytest
import voice_drop_core as core
import voice_drop_models as m

DATA = {"config.json": b"{}", "a.onnx": bytes(range(256)) * 4000, "b_vocab.txt": b"a b c"}
OTHER = {"config.json": b"{}", "other.onnx": b"x" * 1000}


def spec(files):
    return ("org/repo", "rev1", [(n, len(d), hashlib.sha256(d).hexdigest()) for n, d in files.items()])


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("VOICE_DROP_MODELS", str(tmp_path / "models"))
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "hub"))
    monkeypatch.setattr(m, "FILES", {"test": spec(DATA), "other": spec(OTHER)})
    monkeypatch.setattr(m, "SPARE_BYTES", 0)
    return tmp_path


class Response:
    def __init__(self, data, status, fail_after=None):
        self.data, self.status, self.fail_after, self.pos = data, status, fail_after, 0

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, n):
        if self.fail_after is not None:
            n = min(n, self.fail_after - self.pos)
            if n <= 0:
                raise ConnectionResetError("обрыв")
        chunk = self.data[self.pos:self.pos + n]
        self.pos += len(chunk)
        return chunk


class Server:
    """Отдаёт DATA; fails — на сколько байт хватит каждого из первых ответов для a.onnx."""

    def __init__(self, files=DATA, fails=(), ranges=True):
        self.files, self.fails, self.ranges, self.calls = files, list(fails), ranges, []

    def __call__(self, url, offset, timeout):
        name = url.rsplit("/", 1)[1]
        assert url == f"https://huggingface.co/org/repo/resolve/rev1/{name}"
        self.calls.append((name, offset))
        fail = self.fails.pop(0) if self.fails and name == "a.onnx" else None
        if offset and self.ranges:
            return Response(self.files[name][offset:], 206, fail)
        return Response(self.files[name], 200, fail)


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    real = m._fetch_file
    monkeypatch.setattr(m, "_fetch_file", lambda *a: real(*a[:-1], lambda s: None))


def test_download_and_status(env):
    seen = []
    assert m.status("test") == (m.MISSING, 0, m.total_size("test"))
    path = m.download("test", lambda d, t: seen.append((d, t)), opener=Server())
    assert path == m.model_dir("test") == m.local_path("test")
    assert {n: open(os.path.join(path, n), "rb").read() for n in os.listdir(path)} == DATA
    assert m.status("test")[0] == m.READY
    assert seen == sorted(seen) and seen[-1] == (m.total_size("test"),) * 2
    server = Server()
    m.download("test", opener=server)
    assert server.calls == []  # уже на месте


def test_broken_connection_resumes_from_same_byte(env):
    server = Server(fails=[300_000, 200_000])
    m.download("test", opener=server)
    assert [c for c in server.calls if c[0] == "a.onnx"] == [("a.onnx", 0), ("a.onnx", 300_000), ("a.onnx", 500_000)]


def test_stop_keeps_part_and_next_run_continues(env):
    stop = threading.Event()

    def progress(done, total):
        if done > 200_000:
            stop.set()
    with pytest.raises(m.DownloadStopped):
        m.download("test", progress, stop, opener=Server())
    state, done, total = m.status("test")
    assert state == m.PARTIAL and 200_000 < done < total and m.local_path("test") is None
    server = Server()
    m.download("test", opener=server)
    assert server.calls[0][0] == "a.onnx" and server.calls[0][1] > 200_000
    assert m.status("test")[0] == m.READY


def test_server_without_ranges_restarts_file(env):
    m.download("test", opener=Server(fails=[300_000], ranges=False))
    assert open(os.path.join(m.model_dir("test"), "a.onnx"), "rb").read() == DATA["a.onnx"]


def test_corrupted_file_is_not_accepted(env):
    server = Server({**DATA, "a.onnx": b"\0" * len(DATA["a.onnx"])})
    with pytest.raises(m.DownloadError) as e:
        m.download("test", opener=server)
    assert e.value.kind == "file" and m.local_path("test") is None
    assert [c[0] for c in server.calls].count("a.onnx") == 2  # одна повторная попытка


def test_no_network_and_disk_full(env, monkeypatch):
    def offline(url, offset, timeout):
        raise urllib.error.URLError("нет сети")
    with pytest.raises(m.DownloadError) as e:
        m.download("test", opener=offline)
    assert e.value.kind == "network"
    monkeypatch.setattr(m, "SPARE_BYTES", 1 << 60)
    with pytest.raises(m.DownloadError) as e:
        m.download("test", opener=Server())
    assert e.value.kind == "disk"


def test_delete_own(env):
    m.download("test", opener=Server())
    m.delete("test")
    assert m.status("test")[0] == m.MISSING and not os.path.exists(m.model_dir("test"))


def hf_cache(env, revisions):
    """Кэш Hugging Face: revisions = {ревизия: {файл: данные}}, файлы — симлинки на blobs."""
    repo = env / "hub" / "models--org--repo"
    (repo / "blobs").mkdir(parents=True)
    for rev, files in revisions.items():
        snap = repo / "snapshots" / rev
        snap.mkdir(parents=True)
        for name, data in files.items():
            blob = repo / "blobs" / hashlib.sha256(data).hexdigest()
            blob.write_bytes(data)
            (snap / name).symlink_to(os.path.relpath(blob, snap))
    return repo


def test_hf_cache_model_is_used_and_deleted_alone(env):
    repo = hf_cache(env, {"old": {**DATA, **OTHER}})
    assert m.local_path("test") == str(repo / "snapshots" / "old") and m.status("other")[0] == m.READY
    m.delete("test")
    assert m.status("test")[0] == m.MISSING
    assert m.status("other")[0] == m.READY  # соседняя модель того же репозитория цела
    assert len(list((repo / "blobs").iterdir())) == 2  # config.json и other.onnx


def test_hf_cache_shared_blob_is_kept(env):
    repo = hf_cache(env, {"r1": DATA, "r2": {"renamed.onnx": DATA["a.onnx"]}})
    m.delete("test")
    assert (repo / "snapshots" / "r2" / "renamed.onnx").read_bytes() == DATA["a.onnx"]


def test_incomplete_hf_snapshot_is_ignored(env):
    hf_cache(env, {"r1": {"config.json": b"{}", "b_vocab.txt": b"a b c"}})
    assert m.status("test")[0] == m.MISSING


def test_every_listed_model_is_managed():
    assert {name for name, _ in core.MODELS} == set(m.FILES)
    assert m.managed_name("gigaam-v3-e2e-rnnt") == "gigaam-v3-e2e-rnnt"
    assert m.managed_name("gigaam-v3-e2e-rnnt", "int8") == "gigaam-v3-e2e-rnnt-int8"
    assert m.managed_name("gigaam-v3-e2e-rnnt-int8", "int8") == "gigaam-v3-e2e-rnnt-int8"
    assert m.managed_name("org/own") is None and m.managed_name("gigaam-v3-e2e-rnnt", "fp16") is None
    assert m.onnx_asr_args("gigaam-v3-e2e-ctc-int8") == ("gigaam-v3-e2e-ctc", "int8")
    assert m.onnx_asr_args("gigaam-v3-e2e-ctc") == ("gigaam-v3-e2e-ctc", None)


def test_choosing_model_drops_manual_quantization():
    f = core.models_field("gigaam-v3-e2e-rnnt", "int8", "gigaam-v3-e2e-rnnt")
    assert f["value"] == f["loaded"] == "gigaam-v3-e2e-rnnt-int8"
    assert core.settings_to_config([f], {"model": f["value"]}) == ({}, set())
    changes, _ = core.settings_to_config([f], {"model": "gigaam-v3-e2e-rnnt"})
    assert changes == {"model": "gigaam-v3-e2e-rnnt", "quantization": None}


def test_hf_delete_keeps_vocab_shared_with_int8(env, monkeypatch):
    int8 = {"config.json": b"{}", "a.int8.onnx": b"q" * 500, "b_vocab.txt": DATA["b_vocab.txt"]}
    monkeypatch.setattr(m, "FILES", {"test": spec(DATA), "test-int8": spec(int8)})
    hf_cache(env, {"r": {**DATA, **int8}})
    m.delete("test")
    assert m.status("test")[0] == m.MISSING and m.status("test-int8")[0] == m.READY


def test_prepare_model_waits_for_network(env, monkeypatch):
    results = [m.DownloadError("network", "x"), m.DownloadError("network", "x"), None]
    reports, notes, sleeps = [], [], []

    def fake(name, on_progress=None):
        r = results.pop(0)
        if r:
            raise r
    monkeypatch.setattr(m, "download", fake)
    core.prepare_model("test", None, reports.append, lambda key, **kw: notes.append(key), sleeps.append)
    assert not results and sleeps == [30.0, 60.0]
    assert "Жду связи" in reports[0] and len(notes) == 2  # одно уведомление о начале, одно об обрыве


def test_prepare_model_disk_error_is_fatal(env, monkeypatch):
    def fake(name, on_progress=None):
        raise m.DownloadError("disk", "x")
    monkeypatch.setattr(m, "download", fake)
    with pytest.raises(RuntimeError, match="не хватает места"):
        core.prepare_model("test", None, lambda t: None, lambda k, **kw: None)
