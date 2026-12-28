"""Local music segmentation with the inaSpeechSegmenter speech/music CNN weights.

Independent implementation for CPU. No TensorFlow, project checkout or web UI.
See https://github.com/ina-foss/inaSpeechSegmenter for the model and features.
"""
import hashlib
import math
import subprocess
from itertools import groupby

from .ced_inference import ffmpeg, ort_call

NAME = "keras_speech_music_cnn.hdf5"
URL = "https://github.com/ina-foss/inaSpeechSegmenter/releases/download/models/" + NAME
SHA256 = "14379ba71352d8981bc24a15c069c84cf6f78ff2ffe7377d43b32465ebd06e01"


def origin_label(origin):
    """Render cached labels without changing saved projects."""
    return {"OneClick 内置分段": "INA 音乐分段", "OneClick 草稿": "INA 分段草稿",
            "GPU 音乐分段": "INA 音乐分段 · GPU"}.get(origin, origin)


def intervals(raw, duration):
    """Turn (label, start_ms, end_ms) runs into padded, ordered candidates."""
    music, speech = [], []
    restarts = set()
    bridge = False
    quiet_start = None
    for label, a, b in raw:
        if label == "music":
            if quiet_start is not None and a-quiet_start >= 6000:
                restarts.add(a)
            if bridge and music and a - music[-1][1] < 4000:
                music[-1][1] = b
            else:
                music.append([a, b])
        elif label == "speech" and b - a >= 1000:
            speech.append((a, b))
        bridge = label == "noEnergy"
        quiet_start = a if bridge else None

    spans = []
    for a, b in music:
        if b - a <= 40000:
            continue
        # Padding used to join even a 14 s silent gap between full performances.
        restart = (a in restarts and b-a >= 90000 and spans and
                   spans[-1][1]-spans[-1][0] >= 95000)
        a, b = max(0, a - 1000), min(duration, b + 4000)
        if spans and not restart and a - spans[-1][1] < 10000:
            spans[-1][1] = b
        else:
            spans.append([a, b])
    return [dict(start=a, end=b, song="", origin="INA 音乐分段",
                 speech=[[max(a,x), min(b,y)] for x,y in speech if x < b and y > a],
                 reason="本机检测到持续音乐，请试听演唱、插话和首尾。")
            for a,b in spans if b - a > 60000]


def _session(path):
    """Read only known numeric tensors. Never deserialize Keras code."""
    import h5py
    import onnxruntime as ort
    from onnx import helper as h, numpy_helper, TensorProto

    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != SHA256:
            raise ValueError("INA 模型校验失败，请重新运行 --setup。")
    nodes, params = [], []

    def op(kind, *args, **kwargs):
        nodes.append(h.make_node(kind, [f"x{len(nodes)}", *args],
                                 [f"x{len(nodes)+1}"], **kwargs))

    with h5py.File(path, "r") as model:
        def tensor(layer, name, conv=False):
            key = layer + "/" + name
            data = model[f"model_weights/{layer}/{layer}_1/{name}:0"][()]
            if conv:
                data = data.transpose(3, 2, 0, 1)
            params.append(numpy_helper.from_array(data, name=key))
            return key

        for n in range(1, 10):
            conv = n <= 4
            layer = f"conv2d_{n}" if conv else f"dense_{n-4}"
            op("Conv" if conv else "Gemm", tensor(layer, "kernel", conv), tensor(layer, "bias"))
            if n == 9:
                op("Softmax", axis=1)
                break
            op("BatchNormalization", *(tensor(f"batch_normalization_{n}", k)
                for k in ("gamma", "beta", "moving_mean", "moving_variance")), epsilon=0.001)
            op("Relu")
            if n in (1, 3, 4):
                size = [12, 1] if n == 4 else [2, 2]
                op("MaxPool", kernel_shape=size, strides=size,
                   auto_pad="SAME_UPPER" if n == 3 else "VALID")
            if n == 4:
                op("Flatten")
    graph = h.make_graph(nodes, "INA",
        [h.make_tensor_value_info("x0", TensorProto.FLOAT, [None, 1, 68, 21])],
        [h.make_tensor_value_info(f"x{len(nodes)}", TensorProto.FLOAT, [None, 2])], params)
    binary = h.make_model(graph, opset_imports=[h.make_opsetid("", 17)], ir_version=9)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    return ort_call(ort.InferenceSession, binary.SerializeToString(), options, providers=["CPUExecutionProvider"])


def _predict(pcm, session):
    """Evaluate 68-frame contexts every 100 ms for affordable CPU scanning."""
    import numpy as np
    view = np.lib.stride_tricks.sliding_window_view
    frames = view(pcm, 400)[::160]
    high = frames - 0.97 * np.pad(frames[:, :-1], ((0,0),(1,0)), mode="edge")
    energy = np.sum(high ** 2, axis=1)
    edges = np.geomspace(800, 8700, 26)[:23] - 700
    slopes = (np.linspace(0, 8000, 257)[:, None] - edges[:-1]) / np.diff(edges)
    bank = np.maximum(0, np.minimum(slopes[:, :-1], 1 - slopes[:, 1:])) * 2 / (edges[2:] - edges[:-2])
    spectrum = abs(np.fft.rfft(high * np.hanning(400), 512)) ** 2
    mel = np.log(np.maximum(spectrum @ bank, 1e-30)).astype(np.float32)
    windows = view(mel, (68, 21))[::10]
    axes = (2, 3)
    features = (windows - windows.mean(axis=axes, keepdims=True)) / np.maximum(
        windows.std(axis=axes, keepdims=True), 1e-6)
    predictions = np.concatenate([ort_call(session.run, None, {"x0": features[i:i+64]})[0]
                                  for i in range(0, len(features), 64)])
    return energy[34::10][:len(predictions)], predictions


def _decode(odds, cost):
    """Two-state Viterbi, with equal switching costs in both directions."""
    back = []
    delta = 0
    for value in odds:
        back.append((delta > cost, delta >= -cost))
        delta = float(value) + min(cost, max(-cost, delta))
    state = delta > 0
    result = bytearray(len(back))
    for i in reversed(range(len(back))):
        result[i] = state
        state = back[i][state]
    return result


def _runs(labels):
    start = 0
    for label, group in groupby(labels):
        end = start + sum(1 for _ in group)
        yield label, start, end
        start = end


def classify(energy, scores):
    import numpy as np
    nonzero = energy[energy > 0]
    threshold = 0.02 * np.exp(np.log(nonzero).mean()) if len(nonzero) else 0
    active = _decode(np.where(energy > threshold, 1, -1), 1.5)
    logits = np.log(scores.clip(1e-30))
    for busy, a, b in _runs(active):
        if not busy:
            yield "noEnergy", a * 100, b * 100
            continue
        path = _decode(logits[a:b, 1] - logits[a:b, 0], 30 * math.log(10))
        for music, x, y in _runs(path):
            yield ("music" if music else "speech"), (x+a)*100, (y+a)*100


def analyze(source, path, progress, duration=None):
    """Keep only model scores across blocks. Carry 340 ms context over seams."""
    import numpy as np
    session = _session(path)
    command = [ffmpeg(), "-nostdin", "-v", "error", "-i", str(source), "-map", "0:a:0",
               "-vn", "-ar", "16000", "-ac", "1", "-f", "s16le", "pipe:1"]
    pad, block = 5440, 30 * 16000
    samples, scores, energies = 0, [], []
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as ff:
        try:
            prev = bytes(pad * 2)
            current = ff.stdout.read(block * 2)
            while current:
                following = ff.stdout.read(block * 2)
                count = len(current) // 2
                # Extend the last partial 100 ms cell to a full one.
                length = ((count + 1599) // 1600 * 1600 + 2 * pad) * 2
                data = (prev + current + following[:pad*2]).ljust(length, b"\0")
                energy, probs = _predict(np.frombuffer(data, "<i2").astype(np.float32), session)
                energies.append(energy)
                scores.append(probs)
                samples += count
                progress(samples // 16)
                prev, current = current[-pad*2:], following
            if ff.wait() or not samples:
                raise ValueError("无法解码录播音轨。")
        finally:
            if ff.poll() is None:
                ff.kill()
    raw = classify(np.concatenate(energies), np.concatenate(scores))
    return intervals(raw, min(duration or samples // 16, samples // 16))
