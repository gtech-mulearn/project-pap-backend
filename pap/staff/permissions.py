"""Which staff role may do what on /staff/v1/ (admin may do everything).

| Action                                                        | Roles             |
|---------------------------------------------------------------|-------------------|
| Read anything else on /staff/v1/ (records, lists, queues)      | every staff role  |
| Add, correct, withdraw, restore records; official IDs; files   | editor            |
| Reference lists, readers' messages and replies, RTI requests   | editor            |
| Person merges and the merge queue                              | editor            |
| Verified                                                       | checker           |
| Collection template check and upload                           | extractor         |
| Load, approve and import a connected live spreadsheet         | admin             |
| Staff accounts and roles (/staff/v1/users)                     | admin             |
| Activity log with staff names (/staff/v1/activity)            | admin             |
| Block a reader; switch the reader features on or off           | admin             |
| Upload map shapes (they wait, not public)                     | editor            |
| Publish or take back map shapes; map settings                 | admin             |
| Withdraw or restore one shape (`boundary` record)             | admin             |

A view sets `read_roles` and `write_roles` from here; pap/accounts/permissions.py enforces
them, and pap/staff/tests/test_permissions.py checks every route against this table. Writes
on a record are further limited to the states the person's grant covers (Editor.allow).
"""

from __future__ import annotations

from pap.shared.constants import STAFF_CHECKER, STAFF_EDITOR, STAFF_EXTRACTOR, STAFF_ROLES

READ: tuple[str, ...] = STAFF_ROLES
EDIT: tuple[str, ...] = (STAFF_EDITOR,)
VERIFY: tuple[str, ...] = (STAFF_CHECKER,)
UPLOAD: tuple[str, ...] = (STAFF_EXTRACTOR,)
ADMIN_ONLY: tuple[str, ...] = ()
