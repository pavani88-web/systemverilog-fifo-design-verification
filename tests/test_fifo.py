"""Directed tests TC_001..TC_035 (see docs/test_cases.md).

Each test states its own expected values explicitly AND runs under the cycle
scoreboard, the SVA checker and the coverage collector. All tests are written in
terms of DATA_WIDTH and DEPTH, so the whole list is repeated per configuration.
"""

import functools

import cocotb
from cocotb.triggers import ReadOnly, RisingEdge

from fifo_env.agent import read_outputs
from fifo_env.env import DATA_WIDTH, DEPTH, MASK, FifoEnv

POWER_OF_TWO = DEPTH & (DEPTH - 1) == 0


def directed(skip=False, reset=True):
    """Register a test that gets a started env and always runs the final checks."""
    def wrap(fn):
        @functools.wraps(fn)
        async def body(dut):
            env = await FifoEnv.start(dut, fn.__name__, reset=reset)
            await fn(env)
            await env.finish()
        # functools.wraps exposes fn's (env) signature; cocotb must see (dut).
        del body.__wrapped__
        return cocotb.test(skip=skip, timeout_time=20, timeout_unit="ms")(body)
    return wrap


def is_reset_state(o):
    return (o.occupancy, o.empty, o.full, o.rd_data, o.rd_valid, o.overflow, o.underflow) == (
        0, 1, 0, 0, 0, 0, 0)


# ---- Reset ------------------------------------------------------------------------
@directed(reset=False)
async def tc_001_initial_reset(env):
    assert is_reset_state(await env.reset(1)), "one reset edge must be enough"


@directed(reset=False)
async def tc_002_reset_held_multiple_cycles(env):
    for _ in range(8):   # requests during reset must be ignored without error pulses
        assert is_reset_state(await env.reset(1, w=1, r=1, d=MASK))
    o = await env.cycle()
    assert is_reset_state(o)


# ---- Basic transfers ----------------------------------------------------------------
@directed()
async def tc_003_single_write(env):
    o = await env.push(0x5A)
    assert (o.occupancy, o.empty, o.full) == (1, 0, int(DEPTH == 1))
    assert (o.rd_valid, o.rd_data) == (0, 0), "a write must not fall through"


@directed()
async def tc_004_single_read(env):
    await env.push(0x5A)
    o = await env.cycle(r=1)
    assert (o.rd_data, o.rd_valid, o.occupancy, o.empty) == (0x5A & MASK, 1, 0, 1)


@directed()
async def tc_005_consecutive_writes(env):
    for i, d in enumerate(env.pattern(DEPTH), 1):
        o = await env.push(d)
        assert o.occupancy == i


@directed()
async def tc_006_consecutive_reads(env):
    await env.push(*env.pattern(DEPTH))
    for i in range(DEPTH - 1, -1, -1):
        o = await env.cycle(r=1)
        assert (o.occupancy, o.rd_valid) == (i, 1)


@directed()
async def tc_007_fifo_ordering(env):
    for _ in range(4):
        sent = [env.data() for _ in range(DEPTH)]
        await env.push(*sent)
        assert await env.pop(DEPTH) == sent


# ---- Capacity and flags ----------------------------------------------------------------
@directed()
async def tc_008_fill_to_capacity(env):
    o = await env.push(*env.pattern(DEPTH))
    assert (o.occupancy, o.full, o.overflow) == (DEPTH, 1, 0)


@directed()
async def tc_009_drain_to_empty(env):
    sent = env.pattern(DEPTH)
    await env.push(*sent)
    assert await env.pop(DEPTH) == sent
    o = await env.cycle()
    assert (o.occupancy, o.empty, o.underflow) == (0, 1, 0)


@directed()
async def tc_010_full_flag_exact(env):
    for i, d in enumerate(env.pattern(DEPTH), 1):
        o = await env.push(d)
        assert o.full == int(i == DEPTH), f"full wrong after {i} writes"
    assert (await env.cycle(r=1)).full == 0


@directed()
async def tc_011_empty_flag_exact(env):
    o = await env.push(*env.pattern(DEPTH))
    assert o.empty == 0
    for left in range(DEPTH - 1, -1, -1):
        o = await env.cycle(r=1)
        assert o.empty == int(left == 0), f"empty wrong with {left} entries left"


# ---- Rejected requests --------------------------------------------------------------------
@directed()
async def tc_012_overflow_attempt(env):
    sent = env.pattern(DEPTH)
    await env.push(*sent)
    for _ in range(3):
        o = await env.push(~sent[0])
        assert (o.overflow, o.occupancy, o.full) == (1, DEPTH, 1)
    assert (await env.cycle()).overflow == 0, "overflow is a pulse, not sticky"
    assert await env.pop(DEPTH) == sent, "rejected data must not be stored"


@directed()
async def tc_013_underflow_attempt(env):
    await env.push(0x33)
    await env.pop(1)
    for _ in range(3):
        o = await env.cycle(r=1)
        assert (o.underflow, o.occupancy, o.rd_valid, o.rd_data) == (1, 0, 0, 0x33 & MASK)
    assert (await env.cycle()).underflow == 0
    await env.push(0x44)
    assert await env.pop(1) == [0x44 & MASK], "rejected reads must not move the read side"


# ---- Simultaneous requests --------------------------------------------------------------------
@directed(skip=DEPTH == 1)
async def tc_014_simultaneous_read_write(env):
    level = max(1, DEPTH // 2)
    data = env.pattern(level + 3 * DEPTH)
    await env.push(*data[:level])
    for i in range(3 * DEPTH):
        o = await env.cycle(w=1, r=1, d=data[level + i])
        assert (o.occupancy, o.rd_data, o.rd_valid) == (level, data[i], 1)
        assert (o.overflow, o.underflow) == (0, 0)


@directed()
async def tc_015_simultaneous_when_full(env):
    sent = env.pattern(DEPTH)
    await env.push(*sent)
    o = await env.cycle(w=1, r=1, d=~sent[0])
    assert (o.occupancy, o.rd_data, o.rd_valid, o.overflow) == (DEPTH - 1, sent[0], 1, 1)
    assert await env.pop(DEPTH - 1) == sent[1:]


@directed()
async def tc_016_simultaneous_when_empty(env):
    o = await env.cycle(w=1, r=1, d=0x6C)
    assert (o.occupancy, o.rd_valid, o.underflow, o.rd_data) == (1, 0, 1, 0)
    assert await env.pop(1) == [0x6C & MASK]


# ---- Pointer wraparound ------------------------------------------------------------------------
@directed()
async def tc_017_read_pointer_wrap(env):
    data = env.pattern(DEPTH + 2)
    for d in data:           # occupancy stays at 0/1 while both sides pass the wrap point
        await env.push(d)
        assert await env.pop(1) == [d]


@directed()
async def tc_018_write_pointer_wrap(env):
    data = env.pattern(2 * DEPTH)
    await env.push(*data[:DEPTH])
    k = max(1, DEPTH // 2)
    assert await env.pop(k) == data[:k]
    o = await env.push(*data[DEPTH:DEPTH + k])   # these land after the wrap
    assert o.full == 1
    assert await env.pop(DEPTH) == data[k:k + DEPTH]


@directed()
async def tc_019_multiple_wraps(env):
    step = max(1, DEPTH - 1)   # step != DEPTH shifts the wrap position every round
    for _ in range(2 * DEPTH + 2):
        sent = [env.data() for _ in range(step)]
        await env.push(*sent)
        assert await env.pop(step) == sent


# ---- Reset during operation ------------------------------------------------------------------------
@directed()
async def tc_020_reset_during_traffic(env):
    # Assert reset together with every request type at every reachable level.
    for level in range(DEPTH + 1) if DEPTH <= 8 else (0, 1, DEPTH // 2, DEPTH - 1, DEPTH):
        for w, r in ((0, 0), (1, 0), (0, 1), (1, 1)):
            await env.push(*[env.data() for _ in range(level)]) if level else None
            assert is_reset_state(await env.reset(1, w=w, r=r, d=MASK))
            await env.push(0x2B)      # must be the first thing that comes out
            assert await env.pop(1) == [0x2B & MASK]


@directed()
async def tc_021_reset_while_full(env):
    assert (await env.push(*env.pattern(DEPTH))).full == 1
    assert is_reset_state(await env.reset(1))
    sent = env.pattern(DEPTH)[::-1]
    assert (await env.push(*sent)).occupancy == DEPTH
    assert await env.pop(DEPTH) == sent


@directed(skip=DEPTH == 1)
async def tc_022_reset_while_partial(env):
    await env.push(*env.pattern(DEPTH))
    await env.pop(DEPTH // 2)
    assert is_reset_state(await env.reset(1))
    assert (await env.cycle(r=1)).underflow == 1, "old entries must be gone"


# ---- Traffic shape and data ------------------------------------------------------------------------
@directed()
async def tc_023_back_to_back(env):
    for _ in range(3):         # full fill and full drain with no idle cycle between
        sent = [env.data() for _ in range(DEPTH)]
        await env.push(*sent)
        assert await env.pop(DEPTH) == sent


@directed()
async def tc_024_minimum_data(env):
    await env.push(MASK)
    await env.pop(1)
    await env.push(0)
    assert await env.pop(1) == [0]


@directed()
async def tc_025_maximum_data(env):
    await env.push(MASK)
    assert await env.pop(1) == [MASK]


@directed()
async def tc_026_alternating_patterns(env):
    a = int("01" * DATA_WIDTH, 2) & MASK
    sent = [a if i % 2 else a ^ MASK for i in range(DEPTH)]
    for _ in range(2):         # second pass puts the inverse pattern in each location
        await env.push(*sent)
        assert await env.pop(DEPTH) == sent
        sent = [d ^ MASK for d in sent]


@directed()
async def tc_027_repeated_values(env):
    await env.push(*[0x77] * DEPTH)
    assert await env.pop(DEPTH) == [0x77 & MASK] * DEPTH


@directed()
async def tc_028_idle_cycles(env):
    await env.push(0x19)
    await env.pop(1)
    await env.push(*env.pattern(max(1, DEPTH // 2)))
    before = await env.cycle()
    for _ in range(10):        # data input toggles, enables stay low
        assert await env.cycle(d=env.data()) == before


@directed()
async def tc_029_long_stress(env):
    for _ in range(4000):
        await env.cycle(w=env.rng.getrandbits(1), r=env.rng.getrandbits(1), d=env.data())


# ---- Configuration -------------------------------------------------------------------------------------
@directed()
async def tc_030_every_data_bit(env):
    for bit in range(DATA_WIDTH):     # walking one, then walking zero
        for d in (1 << bit, MASK ^ (1 << bit)):
            await env.push(d)
            assert await env.pop(1) == [d]


@directed()
async def tc_031_exact_depth(env):
    accepted = 0
    while (await env.push(accepted)).overflow == 0:
        accepted += 1
        assert accepted <= DEPTH, "accepted more entries than DEPTH"
    assert accepted == DEPTH


@directed(skip=POWER_OF_TWO)
async def tc_032_non_power_of_two_wrap(env):
    # Offset fills so the wrap falls at each possible position of a burst.
    for offset in range(1, DEPTH + 1):
        await env.push(*env.pattern(offset))
        await env.pop(offset)
        sent = [env.data() for _ in range(DEPTH)]
        await env.push(*sent)
        assert await env.pop(DEPTH) == sent


@directed(skip=DEPTH != 1)
async def tc_033_minimum_depth(env):
    for _ in range(4):
        d = env.data()
        o = await env.push(d)
        assert (o.full, o.empty, o.occupancy) == (1, 0, 1)
        o = await env.cycle(w=1, r=1, d=~d)   # full: read wins, write rejected
        assert (o.rd_data, o.overflow, o.empty) == (d, 1, 1)


# ---- Latency and rejection side effects ------------------------------------------------------------------
@directed()
async def tc_034_read_latency_one_edge(env):
    await env.push(0x11)
    await env.pop(1)
    await env.push(0x2E)
    dut = env.dut
    dut.rd_en.value = 1
    await ReadOnly()           # request visible, edge not yet arrived
    o = read_outputs(dut)
    assert (o.rd_data, o.rd_valid) == (0x11 & MASK, 0), "data must not appear before the edge"
    await RisingEdge(dut.clk)
    await ReadOnly()
    o = read_outputs(dut)
    assert (o.rd_data, o.rd_valid) == (0x2E & MASK, 1), "data must appear right after the edge"
    await cocotb.triggers.Timer(1, "ns")
    o = await env.cycle()
    assert (o.rd_data, o.rd_valid) == (0x2E & MASK, 0), "rd_data holds, rd_valid drops"


@directed()
async def tc_035_rejected_requests_have_no_side_effects(env):
    data = env.pattern(3 * DEPTH)
    for rnd in range(2):       # second round starts from a different pointer position
        chunk = data[rnd * DEPTH:(rnd + 1) * DEPTH]
        await env.push(*chunk)
        for _ in range(DEPTH + 1):
            assert (await env.push(MASK)).overflow == 1
        assert await env.pop(DEPTH) == chunk
        for _ in range(DEPTH + 1):
            assert (await env.cycle(r=1)).underflow == 1
        await env.push(data[-1])
        assert await env.pop(1) == [data[-1]]
