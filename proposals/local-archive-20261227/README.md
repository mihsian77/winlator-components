# Local archive candidates (2026-12-27)

Review-only package set collected from the local archive of three Winlator distributions
(Winlator 11.3, Bionic Hub 4, Winlator NeuralScale v6).

Each file is copied byte-for-byte from the extracted APK asset. `manifest.json` records
the source package, original archive path, size and SHA-256.

## Proposed categories

| Category | Files | Notes |
|---|---|---|
| `alsa` | `hub4/alsa.tzst` | shared by hub4 and ns6 (same SHA-256) |
| `fexcore` | `hub4/.../fexcore-2612.tzst` | newest FEXCore build in the local set |
| `turnip` | 5 files from hub4 / ns6 | Turnip 27.0.0, 27.0.0 R3 / optifg, Gen8 V37, WinNative 1.13p |
| `graphics_driver` | `extra_libs.tzst`, `wrapper.tzst` | hub4 and ns6 variants kept separately |
| `pulseaudio` | 3 files from hub4 / ns6 / w113 | hub4 and ns6 are different builds; w113 is a 3-module patch |
| `opengl_freedreno` | `ns6/.../opengl_freedreno.zip` | archive is ZIP, not `.tzst` |
| `wincomponents` | 5 files | directshow2, uvideo, vcrun2005, wmdecoder, xaudio (ns6 / w113 variants) |
| `vkd3d` | `hub4/.../vkd3d-3.0.1.tzst` | plain vkd3d 3.0.1; differs from existing vkd3d-proton 3.0.1 |
| `gladio` / `vortek` / `virgl` / `zink` | 1 file each | w113 graphics drivers |

## Not included

Already present in the repository (same SHA-256 or newer version) and therefore not duplicated:

- `box64-0.4.5.tzst` — older than existing `box64-0.4.5.0807.tzst`
- `d7vk-1.11.tzst` — older than existing `d7vk-2.1.tzst` / `d7vk-2.4.tzst`
- `turnip-26.2.1.tzst` — exact duplicate of existing release asset
- `d8vk-1.0.tzst` — exact duplicate of existing release asset

Cross-package duplicate members were collapsed to one copy (for example `alsa.tzst`,
`directshow2.tzst` and `uvideo.tzst` have identical SHA-256 in two source packages).

## Other local archive groups

Runtime prefixes/rootfs and game-specific upscaler mods are not part of this PR because
they are not component-category assets; they are tracked separately for the runtime backup
and game-mod review handoffs.

License/source notices were not verified for every binary in this pass; review before publishing.
