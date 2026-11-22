# ed25519 (vendored)

Unmodified copy of `lib/ed25519` from MeshCore commit `75b04ef06def54b348400cb1b138afb6749ffd4f`
(originally orlp/ed25519, zlib license, see `license.txt`). MeshCore's `Identity.cpp` includes
`ed_25519.h`, but PlatformIO does not pick up libraries that sit inside another dependency, so it is
copied here. Update it together with the MeshCore pin in `platformio.ini`.
