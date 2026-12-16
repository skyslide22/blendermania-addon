"""Blender <-> Trackmania placement transforms (pure, no bpy data access).

Axes are the item converter's: Blender (x, y, z) -> Trackmania (x, z, -y), so an item looks the same placed in a map
as it does in Blender. Item rotation is yaw (Y), pitch (X), roll (Z) applied roll first:
R = Ry(yaw) @ Rx(pitch) @ Rz(roll), as System.Numerics.Quaternion.CreateFromYawPitchRoll
(TM_GenericMapping QuaternionUtils.CreateFromItemYawPitchRoll).
"""
import math

from mathutils import Matrix, Vector

AXES = Matrix(((1.0, 0.0, 0.0), (0.0, 0.0, 1.0), (0.0, -1.0, 0.0)))   # Blender -> Trackmania
AXES_INV = AXES.transposed()

_GIMBAL = 0.9999999


def ypr_to_rotation(yaw: float, pitch: float, roll: float) -> Matrix:
    """Trackmania rotation matrix (3x3) of a yaw/pitch/roll triple"""
    return (Matrix.Rotation(yaw, 3, "Y") @ Matrix.Rotation(pitch, 3, "X") @ Matrix.Rotation(roll, 3, "Z"))


def rotation_to_ypr(rot: Matrix) -> tuple[float, float, float]:
    """inverse of ypr_to_rotation; in gimbal lock (pitch +-90 deg) roll is 0 and the rest goes into yaw, as the game
    editor saves it (yaw 0 + roll instead placed TinyFactory OffRamp wrong in game, 2026-12-15)"""
    m = rot
    sin_pitch = max(-1.0, min(1.0, -m[1][2]))
    if abs(sin_pitch) > _GIMBAL:
        pitch = math.copysign(math.pi / 2, sin_pitch)
        yaw = math.atan2(-m[2][0], m[0][0])
        roll = 0.0
    else:
        pitch = math.asin(sin_pitch)
        yaw = math.atan2(m[0][2], m[2][2])
        roll = math.atan2(m[1][0], m[1][1])
    return yaw, pitch, roll


def matrix_to_placement(matrix: Matrix, origin_offset=(0.0, 0.0, 0.0)):
    """Blender world matrix of the item origin -> (position, yaw_pitch_roll, scale) in map space.
    origin_offset is added in Blender space before the axis swap (Blender 0,0,0 -> map origin_offset)."""
    loc, quat, scale = matrix.decompose()
    pos = AXES @ (loc + Vector(origin_offset))
    rot = AXES @ quat.to_matrix() @ AXES_INV
    return (pos.x, pos.y, pos.z), rotation_to_ypr(rot), (scale.x, scale.y, scale.z)


def placement_to_matrix(position, yaw_pitch_roll, origin_offset=(0.0, 0.0, 0.0)) -> Matrix:
    """map position + yaw/pitch/roll -> Blender world matrix of the item origin (exact inverse of matrix_to_placement)"""
    rot = AXES_INV @ ypr_to_rotation(*yaw_pitch_roll) @ AXES
    loc = AXES_INV @ Vector(position) - Vector(origin_offset)
    return Matrix.Translation(loc) @ rot.to_4x4()


def pivot_origin(position, yaw_pitch_roll, pivot) -> tuple[float, float, float]:
    """item origin in the map of a placed item: AbsolutePositionInMap + R * PivotPosition
    (TM_GenericMapping ItemUtils.AbsoluteCenterPositionInMap)"""
    origin = Vector(position) + ypr_to_rotation(*yaw_pitch_roll) @ Vector(pivot)
    return origin.x, origin.y, origin.z


def same_placement(pos, ypr, other_pos, other_ypr, pos_tolerance: float = 2e-3, rot_tolerance: float = 1e-4) -> bool:
    """same map position and rotation within float32 round-trip precision (angles compared as rotations)"""
    if any(abs(a - b) > pos_tolerance for a, b in zip(pos, other_pos)):
        return False
    r1, r2 = ypr_to_rotation(*ypr), ypr_to_rotation(*other_ypr)
    return all(abs(r1[i][j] - r2[i][j]) <= rot_tolerance for i in range(3) for j in range(3))
