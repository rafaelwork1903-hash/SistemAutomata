"""Role-based access control for memberships.

Roles are hierarchical: OWNER > ADMIN > MEMBER > VIEWER. The numeric rank
makes comparisons trivial and keeps the DB check to a single integer.
"""

from enum import IntEnum


class Role(IntEnum):
    VIEWER = 10
    MEMBER = 20
    ADMIN = 30
    OWNER = 40

    @classmethod
    def coerce(cls, value: "Role | str | int") -> "Role":
        if isinstance(value, cls):
            return value
        if isinstance(value, str):
            try:
                return cls[value.upper()]
            except KeyError as exc:
                raise ValueError(f"Unknown role {value!r}") from exc
        return cls(int(value))

    def at_least(self, minimum: "Role | str") -> bool:
        return self >= Role.coerce(minimum)


ROLE_NAMES: tuple[str, ...] = tuple(role.name for role in Role)


def role_at_least(role: str | Role, minimum: str | Role) -> bool:
    """Whether ``role`` satisfies the ``minimum`` requirement."""
    return Role.coerce(role).at_least(Role.coerce(minimum))


__all__ = ["ROLE_NAMES", "Role", "role_at_least"]
