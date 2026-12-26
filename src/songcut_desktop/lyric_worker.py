"""Local transcription and word timestamps. Use only a prepared checkpoint."""
from pathlib import Path
import sys
import json
import torch
import whisper


def run(audio, weights, output):
    path = Path(weights).resolve(strict=True)
    srt = output.suffix == ".srt"
    for device in (["cuda","cpu"] if torch.cuda.is_available() else ["cpu"]):
        try:
            print(f"PROGRESS Whisper · {device}", flush=True)
            model = whisper.load_model(str(path), device=device)
            result = model.transcribe(audio,task="transcribe",verbose=None,word_timestamps=not srt,
                                      temperature=0,condition_on_previous_text=False,fp16=device=="cuda")
            break
        except RuntimeError:
            if device == "cpu":
                raise
    segments = result["segments"]
    if srt:
        if not any(seg["text"].strip() for seg in segments):
            raise ValueError("没有可用字幕。")
        with output.open("x", encoding="utf8") as stream:
            whisper.utils.WriteSRT(str(output.parent)).write_result(result,stream)
    else:
        words=[[round(w["start"]*1000),round(w["end"]*1000),w["word"]]
               for segment in segments for w in segment.get("words",[])
               if w["end"]>w["start"] and w["word"].strip()]
        output.write_text(json.dumps(words,ensure_ascii=False),encoding="utf8")


if __name__ == "__main__":
    run(sys.argv[1],sys.argv[2],Path(sys.argv[3]))
