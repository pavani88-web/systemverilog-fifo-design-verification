"""Intentional defects, each defined as ONE textual change to rtl/sync_fifo.sv.

scripts/run_mutations.py applies a change to a copy of the current RTL and saves
the result under mutations/variants/. The baseline file is only ever read.
`expect` is "detected" for real defects and "equivalent" for a change that cannot
alter interface behaviour (used to show how an unkillable mutant is handled).
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Mutant:
    id: str
    category: str
    defect: str
    root_cause: str
    old: str
    new: str
    expect: str = "detected"


M = Mutant
MUTANTS = [
    M("M01_full_early", "Full flag", "full asserts one entry early",
      "Compare against DEPTH-1 instead of DEPTH; one slot is never usable.",
      "full      = (occupancy == FULL_OCC);", "full      = (occupancy >= FULL_OCC - 1'b1);"),
    M("M02_full_stuck_low", "Full flag", "full never asserts",
      "Flag tied off, so writes are never blocked and occupancy passes DEPTH.",
      "full      = (occupancy == FULL_OCC);", "full      = 1'b0;"),
    M("M03_empty_late", "Empty flag", "empty also asserts with one entry left",
      "<= 1 instead of == 0; the last entry can never be read.",
      "empty     = (occupancy == '0);", "empty     = (occupancy <= 1);"),
    M("M04_empty_comb_path", "Empty flag", "empty drops combinationally with wr_en",
      "A request input leaks into a status flag, so a read can be accepted before data is stored.",
      "empty     = (occupancy == '0);", "empty     = (occupancy == '0) && !wr_en;"),
    M("M05_occ_both_increments", "Occupancy", "occupancy counts up when both sides are accepted",
      "The simultaneous case is folded into the write case.",
      "2'b10:   occupancy", "2'b10, 2'b11: occupancy"),
    M("M06_occ_reset_to_one", "Occupancy", "occupancy resets to 1 (off by one)",
      "Wrong reset constant; the FIFO reports an entry that was never written.",
      "occupancy <= '0;\n    end else begin", "occupancy <= OCC_W'(1);\n    end else begin"),
    M("M07_wptr_wraps_early", "Pointer wrap", "write pointer wraps one location early",
      "Wrap compare uses DEPTH-2 in effect; the last location is skipped.",
      "(wr_ptr == LAST_PTR) ? '0 : wr_ptr + 1'b1", "(wr_ptr + 1'b1 >= LAST_PTR) ? '0 : wr_ptr + 1'b1"),
    M("M08_rptr_natural_wrap", "Pointer wrap", "read pointer relies on binary rollover",
      "Explicit wrap removed. Harmless when DEPTH is a power of two, wrong otherwise.",
      "(rd_ptr == LAST_PTR) ? '0 : rd_ptr + 1'b1", "rd_ptr + 1'b1"),
    M("M09_no_overflow_protect", "Overflow protection", "writes are accepted when full",
      "!full qualifier missing from wr_accept.",
      "wr_accept = wr_en && !full;", "wr_accept = wr_en;"),
    M("M10_mem_write_when_full", "Overflow protection", "a rejected write still updates memory",
      "Memory write enable uses wr_en, not wr_accept; the oldest entry is overwritten when full.",
      "if (rst_n && wr_accept) mem", "if (rst_n && wr_en) mem"),
    M("M11_no_underflow_protect", "Underflow protection", "reads are accepted when empty",
      "!empty qualifier missing from rd_accept; occupancy wraps below zero.",
      "rd_accept = rd_en && !empty;", "rd_accept = rd_en;"),
    M("M12_write_through_full", "Simultaneous access", "write accepted when full if a read is also present",
      "A different (plausible) policy than the specified one.",
      "wr_accept = wr_en && !full;", "wr_accept = wr_en && (!full || rd_en);"),
    M("M13_write_blocks_read", "Simultaneous access", "a write suppresses a simultaneous read",
      "Write given priority instead of both being accepted.",
      "rd_accept = rd_en && !empty;", "rd_accept = rd_en && !empty && !wr_en;"),
    M("M14_rptr_not_reset", "Reset", "read pointer is not cleared by reset",
      "Reset branch missing; only visible when reset hits with the pointer away from 0.",
      "if (!rst_n)         rd_ptr <= '0;\n    else if (rd_accept)", "if (rst_n && rd_accept)"),
    M("M15_async_reset", "Reset", "occupancy resets asynchronously",
      "negedge rst_n in the sensitivity list; state changes between clock edges.",
      "always_ff @(posedge clk) begin\n    if (!rst_n) begin\n      occupancy",
      "always_ff @(posedge clk or negedge rst_n) begin\n    if (!rst_n) begin\n      occupancy"),
    M("M16_latency_two", "Read latency", "rd_valid is one cycle late",
      "Extra pipeline stage on the qualifier but not on the data.",
      "rd_valid  <= rd_accept;", "begin rd_valid_q <= rd_accept; rd_valid <= rd_valid_q; end"),
    M("M17_data_not_held", "Read latency", "rd_data follows memory when no read is accepted",
      "Enable missing on the read register.",
      "else if (rd_accept) rd_data <= mem[rd_ptr];", "else                rd_data <= mem[rd_ptr];"),
    M("M18_corrupt_last_slot", "Data / ordering", "bit 0 inverted when written to the last location",
      "Address-dependent corruption, like a coupling fault in one memory row.",
      "mem[wr_ptr] <= wr_data;", "mem[wr_ptr] <= (wr_ptr == LAST_PTR) ? wr_data ^ DATA_WIDTH'(1) : wr_data;"),
    M("M19_order_swap", "Data / ordering", "adjacent entries are read in swapped order",
      "Read address bit 0 inverted while more than two entries are stored.",
      "rd_data <= mem[rd_ptr];", "rd_data <= mem[(occupancy > 2 && (rd_ptr ^ 1'b1) <= LAST_PTR) ? rd_ptr ^ 1'b1 : rd_ptr];"),
    M("M20_overflow_sticky", "Error flags", "overflow never clears without reset",
      "Pulse implemented as a sticky flag.",
      "overflow  <= wr_en && full;", "overflow  <= overflow || (wr_en && full);"),
    M("M21_underflow_masked", "Error flags", "underflow is not reported when a write is also present",
      "Extra !wr_en term; only the simultaneous-at-empty case is wrong.",
      "underflow <= rd_en && empty;", "underflow <= rd_en && empty && !wr_en;"),
    M("M22_early_mem_write", "Equivalent", "memory is written on every non-full cycle, even without wr_en",
      "The extra write goes to the next free location, which is always overwritten before it can be read. "
      "It wastes power but cannot be seen at the interface.",
      "if (rst_n && wr_accept) mem", "if (rst_n && !full) mem", expect="equivalent"),
]
