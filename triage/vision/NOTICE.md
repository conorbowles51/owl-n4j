# The models and methods these readers use

| Reader | Model or method | Licence |
|---|---|---|
| Printed text, plate characters | PaddleOCR PP-OCRv6 medium models in ONNX form, run by RapidOCR on ONNX Runtime | Apache 2.0 (models, RapidOCR), MIT (ONNX Runtime) |
| Objects, plate finding | OWLv2, google/owlv2-base-patch16-ensemble | Apache 2.0 |
| People | RT-DETR, PekingU/rtdetr_r50vd | Apache 2.0 |
| People across frames | ByteTrack, Zhang and others 2022 (arXiv:2110.06864), written out from the paper | MIT (the authors' code) |
| Image search | SigLIP, google/siglip-so400m-patch14-384 | Apache 2.0 |
| Sounds | PANNs CNN14, Kong, Cao, Iqbal, Wang, Wang and Plumbley 2020, zenodo.org/records/3987831 | Code MIT; model file CC BY 4.0, unchanged |

`weights.lock` names every model file with its address and SHA-256.
