import itertools

import pytest

from app.core.errors import AppError
from app.modules.bookings.state_machine import (
    ACTOR_ADMIN,
    ACTOR_CUSTOMER,
    ACTOR_TECHNICIAN,
    TERMINAL,
    TRANSITIONS,
    BookingStatus,
    check_transition,
)

ACTORS = (ACTOR_CUSTOMER, ACTOR_TECHNICIAN, ACTOR_ADMIN)


@pytest.mark.parametrize(
    ("current", "target", "actor"), itertools.product(BookingStatus, BookingStatus, ACTORS)
)
def test_every_combination_matches_the_table(current, target, actor):
    allowed = TRANSITIONS.get((current, target))
    if allowed is not None and actor in allowed:
        check_transition(current.value, target, actor)  # no error
    else:
        expected = 403 if allowed is not None else 409
        with pytest.raises(AppError) as err:
            check_transition(current.value, target, actor)
        assert err.value.status_code == expected


def test_terminal_states_have_no_way_out():
    assert not [t for (frm, _), t in TRANSITIONS.items() if frm in TERMINAL]


def test_nothing_enters_pending_and_every_state_is_reachable():
    targets = {to for (_, to) in TRANSITIONS}
    assert BookingStatus.PENDING not in targets
    assert targets | {BookingStatus.PENDING} == set(BookingStatus)


def test_customers_can_only_ever_cancel():
    for (_, to), actors in TRANSITIONS.items():
        if ACTOR_CUSTOMER in actors:
            assert to is BookingStatus.CANCELLED


def test_only_the_technician_can_do_the_work():
    for (_, to), actors in TRANSITIONS.items():
        if to in (BookingStatus.ACCEPTED, BookingStatus.IN_PROGRESS, BookingStatus.COMPLETED):
            assert actors == {ACTOR_TECHNICIAN}


def test_unknown_status_is_refused():
    with pytest.raises(AppError) as err:
        check_transition("WHATEVER", BookingStatus.CONFIRMED, ACTOR_ADMIN)
    assert err.value.status_code == 409
