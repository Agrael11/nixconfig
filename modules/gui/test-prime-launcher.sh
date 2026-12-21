#!/usr/bin/env bash
# Hardware-independent regression test for the actual launcher environment.
set -euo pipefail
cd "$(dirname "$0")"
source ./prime-launcher.sh
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

# Start from the desktop's AMD-only environment.
export __EGL_VENDOR_LIBRARY_FILENAMES=mesa
export VK_LOADER_DRIVERS_DISABLE='*nvidia*'
export DRI_PRIME=0
export VK_ICD_FILENAMES=old
ln -s ../../drivers/nvidia "$tmp/driver"
towa_gpu_profile "$tmp/driver"
test "$__NV_PRIME_RENDER_OFFLOAD" = 1
test "$__GLX_VENDOR_LIBRARY_NAME" = nvidia
test "$__VK_LAYER_NV_optimus" = NVIDIA_only
test -z "${__EGL_VENDOR_LIBRARY_FILENAMES+x}"
test -z "${VK_LOADER_DRIVERS_DISABLE+x}"
test -z "${DRI_PRIME+x}"
test -z "${VK_ICD_FILENAMES+x}"
bash -c 'test "$__NV_PRIME_RENDER_OFFLOAD" = 1 && test "$__GLX_VENDOR_LIBRARY_NAME" = nvidia'

# When Windows owns the RTX (or it is momentarily unbound), launchers fall back.
ln -sfn ../../drivers/vfio-pci "$tmp/driver"
towa_gpu_profile "$tmp/driver"
test "$__GLX_VENDOR_LIBRARY_NAME" = mesa
test "$VK_LOADER_DRIVERS_DISABLE" = '*nvidia*'
test -z "${__NV_PRIME_RENDER_OFFLOAD+x}"
test -z "${__VK_LAYER_NV_optimus+x}"
rm "$tmp/driver"
towa_gpu_profile "$tmp/driver"
test "$__GLX_VENDOR_LIBRARY_NAME" = mesa

echo 'Launcher environment tests passed.'
