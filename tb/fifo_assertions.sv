// -----------------------------------------------------------------------------
// fifo_assertions : concurrent SVA checker, bound into every sync_fifo instance
//
// Every assertion AP_x has a matching cover property CP_x on its trigger, so a
// report can show that the assertion was really exercised and did not pass
// vacuously. Failures are counted in sva_fail_count and printed with the tag
// [SVA-FAIL]; the test environments read the counter and fail the test.
//
// Sampling: concurrent assertions sample signals just before the clock edge, so
// "x |=> y" reads "if x was true going into this edge, y is true going into the
// next edge", which is exactly the registered behaviour being specified.
//
// Requires a simulator with concurrent SVA (Verilator here). Icarus Verilog does
// not execute these; it runs the immediate checks inside tb_fifo.sv instead.
// -----------------------------------------------------------------------------
`default_nettype none

`define FIFO_AP(NAME, TRIG, EXPR) \
  AP_``NAME: assert property (@(posedge clk) disable iff (!rst_n) (TRIG) |=> (EXPR)) \
    else sva_fail(`"AP_``NAME`"); \
  CP_``NAME: cover property (@(posedge clk) disable iff (!rst_n) (TRIG));

`define FIFO_INV(NAME, EXPR) \
  AP_``NAME: assert property (@(posedge clk) (seen_reset) |-> (EXPR)) \
    else sva_fail(`"AP_``NAME`"); \
  CP_``NAME: cover property (@(posedge clk) (seen_reset));

module fifo_assertions #(
    parameter int unsigned DATA_WIDTH = 8,
    parameter int unsigned DEPTH      = 16,
    parameter int unsigned OCC_W      = 5,
    parameter int unsigned PTR_W      = 4
) (
    input wire logic                  clk,
    input wire logic                  rst_n,
    input wire logic                  wr_en,
    input wire logic                  rd_en,
    input wire logic [DATA_WIDTH-1:0] wr_data,
    input wire logic [DATA_WIDTH-1:0] rd_data,
    input wire logic                  rd_valid,
    input wire logic                  full,
    input wire logic                  empty,
    input wire logic [OCC_W-1:0]      occupancy,
    input wire logic                  overflow,
    input wire logic                  underflow,
    // white-box connections
    input wire logic [PTR_W-1:0]      wr_ptr,
    input wire logic [PTR_W-1:0]      rd_ptr,
    input wire logic [DATA_WIDTH-1:0] mem_at_rd,   // mem[rd_ptr]
    input wire logic [DATA_WIDTH-1:0] mem [0:DEPTH-1]
);

  int unsigned sva_fail_count /* verilator public_flat_rd */ = 0;

  // Assertions are meaningful only after the first reset edge.
  /* verilator lint_off PROCASSINIT */  // checker-only flag, not hardware
  logic seen_reset = 1'b0;
  /* verilator lint_on PROCASSINIT */
  always_ff @(posedge clk) if (!rst_n) seen_reset <= 1'b1;

  function automatic void sva_fail(input string name);
    sva_fail_count = sva_fail_count + 1;
    if (sva_fail_count <= 20) $display("[SVA-FAIL] %s time=%0t", name, $time);
  endfunction

  // Accepted / rejected requests, derived here from the interface (not taken
  // from the DUT) so that a broken accept term in the DUT is still caught.
  wire logic at_full  = (int'(occupancy) == int'(DEPTH));
  wire logic at_empty = (occupancy == '0);
  wire logic wr_ok    = wr_en && !at_full;
  wire logic rd_ok    = rd_en && !at_empty;
  wire logic wr_bad   = wr_en && at_full;
  wire logic rd_bad   = rd_en && at_empty;

  // ---- Invariants -----------------------------------------------------------
  // An unsigned counter cannot be negative; going below zero would wrap to a
  // value above DEPTH, so OCC_RANGE covers both "too high" and "negative".
  `FIFO_INV(OCC_RANGE,   int'(occupancy) <= int'(DEPTH))
  `FIFO_INV(EMPTY_DEF,   empty == at_empty)
  `FIFO_INV(FULL_DEF,    full == at_full)
  `FIFO_INV(NOT_BOTH,    !(full && empty))
  `FIFO_INV(WPTR_RANGE,  int'(wr_ptr) < int'(DEPTH))
  `FIFO_INV(RPTR_RANGE,  int'(rd_ptr) < int'(DEPTH))
  // (wr_ptr - rd_ptr) mod DEPTH must equal occupancy mod DEPTH
  `FIFO_INV(PTR_OCC,
            (int'(rd_ptr) + int'(occupancy)) % int'(DEPTH) == int'(wr_ptr))

  // ---- Occupancy ------------------------------------------------------------
  `FIFO_AP(OCC_INC,      wr_ok && !rd_ok, occupancy == $past(occupancy) + 1'b1)
  `FIFO_AP(OCC_DEC,      rd_ok && !wr_ok, occupancy == $past(occupancy) - 1'b1)
  `FIFO_AP(OCC_HOLD_RW,  wr_ok && rd_ok,  $stable(occupancy))

  // ---- Pointers -------------------------------------------------------------
  `FIFO_AP(WPTR_ADV,  wr_ok && int'(wr_ptr) != int'(DEPTH) - 1, wr_ptr == $past(wr_ptr) + 1'b1)
  `FIFO_AP(WPTR_WRAP, wr_ok && int'(wr_ptr) == int'(DEPTH) - 1, wr_ptr == '0)
  `FIFO_AP(RPTR_ADV,  rd_ok && int'(rd_ptr) != int'(DEPTH) - 1, rd_ptr == $past(rd_ptr) + 1'b1)
  `FIFO_AP(RPTR_WRAP, rd_ok && int'(rd_ptr) == int'(DEPTH) - 1, rd_ptr == '0)
  `FIFO_AP(WPTR_HOLD, !wr_ok, $stable(wr_ptr))
  `FIFO_AP(RPTR_HOLD, !rd_ok, $stable(rd_ptr))

  // ---- Data path ------------------------------------------------------------
  `FIFO_AP(MEM_WRITE,   wr_ok, mem[$past(wr_ptr)] == $past(wr_data))
  // A rejected write must not corrupt the oldest entry, which is exactly the
  // location an unprotected write pointer would hit when the FIFO is full.
  `FIFO_AP(WR_REJ_DATA, wr_bad && !rd_en, mem_at_rd == $past(mem_at_rd))
  `FIFO_AP(RD_LATENCY,  rd_ok, rd_valid && rd_data == $past(mem_at_rd))
  `FIFO_AP(RD_NO_VALID, !rd_ok, !rd_valid)
  `FIFO_AP(RD_HOLD,     !rd_ok, $stable(rd_data))

  // ---- Error pulses ---------------------------------------------------------
  `FIFO_AP(OVF_SET,  wr_bad,  overflow)
  `FIFO_AP(OVF_CLR,  !wr_bad, !overflow)
  `FIFO_AP(UNF_SET,  rd_bad,  underflow)
  `FIFO_AP(UNF_CLR,  !rd_bad, !underflow)

  // ---- Idle -----------------------------------------------------------------
  `FIFO_AP(IDLE_STABLE, !wr_en && !rd_en,
           $stable(occupancy) && $stable(wr_ptr) && $stable(rd_ptr) && $stable(rd_data))

  // ---- Reset (must not be disabled by reset) ---------------------------------
  AP_RESET: assert property (@(posedge clk) (!rst_n) |=>
      (occupancy == '0 && empty && !full && wr_ptr == '0 && rd_ptr == '0 &&
       rd_data == '0 && !rd_valid && !overflow && !underflow))
    else sva_fail("AP_RESET");
  CP_RESET: cover property (@(posedge clk) (!rst_n));

  final if (sva_fail_count != 0) $display("[SVA-SUMMARY] failures=%0d", sva_fail_count);

endmodule

bind sync_fifo fifo_assertions #(
    .DATA_WIDTH(DATA_WIDTH), .DEPTH(DEPTH), .OCC_W(OCC_W), .PTR_W(PTR_W)
) u_sva (
    .clk, .rst_n, .wr_en, .rd_en, .wr_data, .rd_data, .rd_valid, .full, .empty,
    .occupancy, .overflow, .underflow, .wr_ptr, .rd_ptr,
    .mem_at_rd(mem[rd_ptr]), .mem(mem)
);

`undef FIFO_AP
`undef FIFO_INV
`default_nettype wire
