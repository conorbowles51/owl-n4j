# Both kinds of the picture readers in one build, on a builder that does not see this machine's images.
#   WEIGHTS=<folder from get-weights.sh> docker buildx bake --allow=fs.read=$WEIGHTS -f triage/models/package/vision.hcl rocm \
#     --set rocm.output=type=docker,dest=loupe-vision-rocm-full.tar
variable "WEIGHTS" {}
variable "KIND" { default = "rocm" }
# PyTorch 2.14 on ROCm 10.2, Ubuntu 24.04, Python 3.12. AMD lists the Radeon AI PRO R9700 (gfx1201) for it.
variable "ROCM" { default = "rocm/pytorch:rocm10.2.0_ubuntu24.04_py3.12_pytorch_release_2.14.0@sha256:09e113800d9983013e5d16c7bed498a893abf4842e2140ca2e8495afac6dabdb" }

target "libraries" {
  context = "triage/vision"
  target  = "libraries"
  args    = { BASE = ROCM, TORCH = "" }
}
target "app" {
  context = "triage/vision"
  args    = { BASE = ROCM, TORCH = "" }
}
target "rocm" {
  context    = "triage/vision"
  dockerfile = "../models/package/vision.Dockerfile"
  args       = { KIND = KIND }
  contexts = {
    "loupe-vision:rocm"           = "target:app"
    "loupe-vision:rocm-libraries" = "target:libraries"
    weights                       = WEIGHTS
  }
  tags = ["loupe-vision:rocm-full"]
}
