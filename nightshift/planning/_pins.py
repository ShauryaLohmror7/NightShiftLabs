"""Content pins for organizer text and the inspected workflow source/lock archive."""

# protocol SHA-256 -> (protocol path, package slug, compiled.workflow archive SHA-256)
REVIEWED = {
    "3f226b029f72915fba1712949adbc100f5497a965aca1ad808562b29ff4f1c44": (
        "challenges/level-1-wash-check.md",
        "w02-wash-check",
        "c4b73dda130560db02c7e2dd596b6b01487c95e5392fa50728ab7a9d691e7e32",
    ),
    "ec4bc3ca25689ccfa57db5778f23996cc0bf3cc0e4b52f22f329133bfd70984e": (
        "challenges/level-2-spin-down.md",
        "w03-spin-down",
        "d385bfc71240146592be19977fc2d81220c2d4fa23cfb6581aa85336a0e49f1b",
    ),
    "6c1f34afcabbdbe0ff8cc7fde0a9490ac6ac32ebd801d762610b8326a86e0aa9": (
        "challenges/level-3-standard-curve.md",
        "w04-standard-curve",
        "9600c39d7e08424cd6e44fdd092ca1272ceec4c356ec18e1cefda41448e0d8b5",
    ),
    "474b2d57d6d553625f7e8c4705de7e48433c3a344fa20e5dacf027eacad08b6a": (
        "challenges/level-4-lights-out.md",
        "w05-lights-out",
        "33ec13f207a41367ca7ec873fba628d41f3f5be3f2afeb0fdcb7e2b087a07821",
    ),
    "66b210b31d36e8e5479da1b713580f64a3f7494e58f41ba8f5bdf0b5ba98b237": (
        "challenges/level-5-manual-read.md",
        "w06-manual-read",
        "060315b3e05c7294a20b84e245df5f6cf13751bf2b73d084e11e400eda0e6cac",
    ),
    "2d21960cdfd10172875db6663440249cdf3b05e59f6ee0c8fe85099d19aba900": (
        "challenges/level-6-kinetic-read.md",
        "w07-kinetic-read",
        "56b94be3baea4409b0c1bca45d7e52e25ac5cb4237bc62ec8a8f3dcd40978937",
    ),
    "40e1fffc6b48c5786225d8d8198dd10d0212f6ef4cc0c0e1b25e453af97f1633": (
        "challenges/level-7-five-plates.md",
        "w08-five-plates",
        "ef3b929d34f072c016d3fa4d8991508cd6ee5184abaa8e697cea00e81884e272",
    ),
}

# Reviewed Prefect entrypoint and its native SDK delegate in the same package's protocol.py.
PREFECT_DELEGATES = {"w08-five-plates": ("workflow.py:five_plates_flow", "run_five_plates")}
