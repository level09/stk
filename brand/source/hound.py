from dataclasses import dataclass

TILE = 32
CAP = TILE // 2
GAP = 5
NOSE = TILE - 1
JAW = CAP - 1


@dataclass(frozen=True)
class Hound:
    eye_depth: int = 3

    @property
    def path(self):
        # Reflect the control point through the join to keep the nape smooth.
        x, y = JAW, 13
        cx, cy = 11, 21
        rx, ry = 2 * x - cx, 2 * y - cy
        radius = 6
        chin = CAP + radius
        brow = CAP // 2
        assert rx - x == x - cx and ry - y == y - cy
        assert chin < NOSE - 6 and 0 < self.eye_depth / 2 < JAW - brow
        return (
            f"M1 {TILE - 3} Q{cx} {cy} {x} {y} Q{rx} {ry} 9 10 Q15 8 12 12 Q10 15 3 17 "
            f"L7 9 Q8 7 11 6 L14 5 Q20 3 {NOSE - 8} {brow} L{NOSE} 10 Q30 {JAW} 25 {JAW} "
            f"H{chin} Q{CAP} {JAW} {CAP} {JAW + radius} V25 Z "
            f"M21 {brow} L17 {brow} Q20 {brow + self.eye_depth} 21 {brow} Z"
        )
