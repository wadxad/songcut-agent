# Windows 版第三方组件

- 普通话歌声对齐采用 [URKTV Small v2](https://huggingface.co/urktv/urktv-align-cmn) 的 int8 ONNX 权重和字典。Copyright 2026 URKTV。原始修改说明随模型安装在 models/align/NOTICE。与下述千问模型均适用 Apache-2.0，条款见 Songcut-LICENSE.txt。
- [Qwen3-ForcedAligner-0.6B](https://huggingface.co/Qwen/Qwen3-ForcedAligner-0.6B) © Alibaba Qwen team。词表来自原始仓库，推理使用 [Chris-Kode 的 ONNX 转换](https://huggingface.co/Chris-Kode/qwen3-forced-aligner-0.6b-onnx)，该转换采用整段注意力、内置特征提取、图优化和 4 位量化。上述模型文件均原样分发，精确版本和摘要见 app/songcut_desktop/align_assets.py。
- 可选人声分离模型 UVR-MDX-NET-Inst_HQ_3 来自 [Ultimate Vocal Remover](https://github.com/TRvlvr/model_repo/releases/tag/all_public_uvr_models)，不随安装包分发。
- 粤语读音核对采用 [ToJyutping 3.3.0](https://github.com/CanCLID/ToJyutping)，BSD-2-Clause 许可和版权声明保留在 wheel 的 dist-info/licenses/LICENSE 中。
- 中文歌词读音辅助匹配采用 [pypinyin](https://github.com/mozillazg/python-pinyin)，MIT 许可随 wheel 的 dist-info/licenses/LICENSE.txt 分发。

- 本地人物取景采用 [nagadomi 的 lbpcascade_animeface](https://github.com/nagadomi/lbpcascade_animeface)，MIT 许可与版权声明保留在 app/songcut_desktop/assets/lbpcascade_animeface.xml 中。

Songcut Agent 源码采用 Apache-2.0，见 Songcut-LICENSE.txt。第三方组件保留各自的许可。在线版按需下载，离线版包含同一组固定版本。

- [CPython 3.12.10](https://www.python.org/downloads/release/python-31210/) 的许可在 LICENSE.txt。[pip 25.3](https://pypi.org/project/pip/25.3/) 的许可在 tools 下。
- wheels.lock 列出 Windows 依赖的文件名、SHA-256、字节数和相对 https://files.pythonhosted.org/packages/ 的路径。安装后可在 Lib/site-packages 下各包的 dist-info、licenses 和包目录查看相应声明。各包源码可按文件名中的发行名和版本在 https://pypi.org/ 查询。
- PySide6 与 Qt 以动态库形式分发，保留替换这些库和为调试此类修改进行逆向工程的权利。源代码见 [Qt for Python](https://download.qt.io/official_releases/QtForPython/) 和 [Qt](https://download.qt.io/archive/qt/)，请按 wheels.lock 中版本选择。许可见 https://www.gnu.org/licenses/lgpl-3.0.html 及各模块声明。
- FFmpeg 和 FFprobe 作为独立程序运行。Gyan essentials 构建的许可、说明与程序位于 Lib/site-packages/ffmpeg/binaries。可从 [FFmpeg 对应源码](https://github.com/FFmpeg/FFmpeg/archive/ea3d24bbe3.tar.gz) 和 [构建站点](https://www.gyan.dev/ffmpeg/builds/) 获取源代码和构建信息。参见 https://www.gnu.org/licenses/gpl-3.0.html 。
- 音乐分段使用 [inaSpeechSegmenter](https://github.com/ina-foss/inaSpeechSegmenter) 的 keras_speech_music_cnn.hdf5，许可见 INA-LICENSE.txt。
- 歌声分析使用 [mispeech/ced-small](https://huggingface.co/mispeech/ced-small) 的原始 ONNX 权重，Apache-2.0，条款见 Songcut-LICENSE.txt。这两个模型的来源和摘要分别见 app/songcut_agent 下的 ina.py、ced_inference.py 与 scan.py。

- 本机转写使用 [OpenAI Whisper](https://github.com/openai/whisper) 的[多语种 Large-v3 Turbo Q5_0 权重](https://huggingface.co/ggerganov/whisper.cpp/blob/main/ggml-large-v3-turbo-q5_0.bin) 和 [whisper.cpp](https://github.com/ggml-org/whisper.cpp) / [ggml](https://github.com/ggml-org/ggml)，许可见 WHISPER-LICENSE.txt。[pywhispercpp](https://github.com/absadiki/pywhispercpp) 的许可随对应 wheel 分发。
