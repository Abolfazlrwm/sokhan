---
language:
- fa
license: cc-by-4.0
base_model: givia/whisper-large-v3-turbo-persian
base_model_relation: quantized
library_name: ctranslate2
pipeline_tag: automatic-speech-recognition
tags:
- faster-whisper
- ctranslate2
- whisper
- persian
- farsi
- speech-recognition
---

# Whisper large-v3-turbo Persian — CTranslate2 {{quantization}} for faster-whisper

The Persian speech engine of [Sokhan](https://github.com/Abolfazlrwm/sokhan):
[`givia/whisper-large-v3-turbo-persian`]({{source_url}}) at commit
`{{source_revision}}` (its v5 release, with timestamps), converted to the
CTranslate2 format that [faster-whisper](https://github.com/SYSTRAN/faster-whisper)
loads, with {{quantization}} weights.

**All credit for the model belongs to its authors.** This repository changes
nothing but the file format and the weight precision; read the
[original model card]({{source_url}}) for the training data (and its
attribution list), the evaluation and the limitations, which all apply here.

## Changes from the original (CC-BY-4.0 §3(a)(1)(B))

- Converted with `ctranslate2.converters.TransformersConverter`
  (CTranslate2 {{ctranslate2}}); `tokenizer.json` and
  `preprocessor_config.json` copied unchanged.
- Weights quantized to **{{quantization}}** (about half the size of the
  float16 original). Load with `compute_type="int8"` on CPU, or
  `int8_float16` on a GPU.

`conversion.json` records the source commit, the SHA-256 of every input and
output file and the exact library versions, so the conversion can be
repeated and compared byte for byte. `model.bin` SHA-256:
`{{model_sha256}}`.

## Usage

```python
from faster_whisper import WhisperModel

model = WhisperModel("{{repo_id}}", device="cpu", compute_type="int8")
segments, _ = model.transcribe("audio.wav", language="fa", vad_filter=True)
for segment in segments:
    print(f"{segment.start:6.2f} {segment.end:6.2f}  {segment.text}")
```

In Sokhan set `WHISPER_MODEL_SIZE={{repo_id}}` and pin
`WHISPER_MODEL_REVISION` to a commit of this repository.

## Evaluation in Sokhan

Measured with Sokhan's public benchmark (Common Voice fa clips, punctuation
not scored, paired bootstrap intervals). Several fixture sentences occur in
the Common Voice splits this model was trained on, so Sokhan reports it on
the held-out clips only: see the
[benchmark README](https://github.com/Abolfazlrwm/sokhan/blob/main/benchmarks/README.md).

## License

[CC-BY-4.0](https://creativecommons.org/licenses/by/4.0/), inherited from the
original model. Attribution: givia,
[whisper-large-v3-turbo-persian]({{source_url}}); conversion by the Sokhan
project.
