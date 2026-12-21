# Sourced by the gaming launchers only. On Laptop2 the RTX can be owned by
# either Linux or the VM; never request NVIDIA when the native driver is absent.
# Allow the path argument for tests. The production Nix wrapper supplies sysfs.
towa_gpu_profile() {
    local driver
    driver="$(readlink "${1:-/sys/bus/pci/devices/0000:01:00.0/driver}" 2>/dev/null || true)"
    unset __NV_PRIME_RENDER_OFFLOAD_PROVIDER VK_ICD_FILENAMES VK_DRIVER_FILES
    if [ "${driver##*/}" = nvidia ]; then
        unset __EGL_VENDOR_LIBRARY_FILENAMES VK_LOADER_DRIVERS_DISABLE DRI_PRIME
        export __NV_PRIME_RENDER_OFFLOAD=1
        export __GLX_VENDOR_LIBRARY_NAME=nvidia
        export __VK_LAYER_NV_optimus=NVIDIA_only
    else
        unset __NV_PRIME_RENDER_OFFLOAD __VK_LAYER_NV_optimus DRI_PRIME
        export __GLX_VENDOR_LIBRARY_NAME=mesa
        export __EGL_VENDOR_LIBRARY_FILENAMES=/run/opengl-driver/share/glvnd/egl_vendor.d/50_mesa.json:/run/opengl-driver-32/share/glvnd/egl_vendor.d/50_mesa.json
        export VK_LOADER_DRIVERS_DISABLE='*nvidia*'
    fi
}
