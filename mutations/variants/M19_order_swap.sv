// *** INTENTIONALLY FAULTY RTL - DO NOT USE ***
// Mutant M19_order_swap: adjacent entries are read in swapped order
// Generated from rtl/sync_fifo.sv by scripts/run_mutations.py
// -----------------------------------------------------------------------------
// sync_fifo : parameterized single-clock FIFO, registered read, non-fall-through
//
// Specification: docs/design_specification.md  (REQ-xxx tags refer to it)
//
// Acceptance policy (REQ-030..032): a request is judged ONLY against the flags
// visible before the clock edge.
//   write accepted = wr_en && !full        read accepted = rd_en && !empty
// So when full, a simultaneous read+write accepts the read and rejects the
// write (overflow). When empty, it accepts the write and rejects the read
// (underflow). There is no bypass path from wr_data to rd_data.
// -----------------------------------------------------------------------------
`default_nettype none

module sync_fifo #(
    parameter int unsigned DATA_WIDTH = 8,
    parameter int unsigned DEPTH      = 16,
    // Derived. Do not override.
    localparam int unsigned OCC_W = $clog2(DEPTH + 1)
) (
    input  wire logic                  clk,
    input  wire logic                  rst_n,      // synchronous, active low
    input  wire logic                  wr_en,
    input  wire logic                  rd_en,
    input  wire logic [DATA_WIDTH-1:0] wr_data,
    output logic      [DATA_WIDTH-1:0] rd_data,    // registered, holds last value
    output logic                       rd_valid,   // rd_data was loaded by the last edge
    output logic                       full,
    output logic                       empty,
    output logic      [OCC_W-1:0]      occupancy,
    output logic                       overflow,   // one-cycle pulse: write rejected
    output logic                       underflow   // one-cycle pulse: read rejected
);

  // ---------------------------------------------------------------------------
  // Parameter checks and derived constants (REQ-002)
  // ---------------------------------------------------------------------------
  if (DATA_WIDTH < 1) begin : g_bad_width
    $error("sync_fifo: DATA_WIDTH must be >= 1");
  end
  if (DEPTH < 1) begin : g_bad_depth
    $error("sync_fifo: DEPTH must be >= 1");
  end

  // $clog2(1) is 0, so DEPTH = 1 still needs a legal 1-bit pointer.
  localparam int unsigned PTR_W = (DEPTH > 1) ? $clog2(DEPTH) : 1;
  localparam logic [PTR_W-1:0] LAST_PTR = PTR_W'(DEPTH - 1);
  localparam logic [OCC_W-1:0] FULL_OCC = OCC_W'(DEPTH);

  // ---------------------------------------------------------------------------
  // State
  // ---------------------------------------------------------------------------
  logic [DATA_WIDTH-1:0] mem [0:DEPTH-1];
  logic [PTR_W-1:0]      wr_ptr;
  logic [PTR_W-1:0]      rd_ptr;

  // ---------------------------------------------------------------------------
  // Status flags and request qualification (combinational, from registers only)
  // ---------------------------------------------------------------------------
  logic wr_accept;
  logic rd_accept;

  always_comb begin
    full      = (occupancy == FULL_OCC);
    empty     = (occupancy == '0);
    wr_accept = wr_en && !full;
    rd_accept = rd_en && !empty;
  end

  // ---------------------------------------------------------------------------
  // Storage write port. Contents are not reset: occupancy makes them unreachable.
  // Read and write addresses can only be equal when full or empty, and then just
  // one side is accepted, so there is never a same-address read/write collision.
  // ---------------------------------------------------------------------------
  always_ff @(posedge clk) begin
    if (rst_n && wr_accept) mem[wr_ptr] <= wr_data;
  end

  // ---------------------------------------------------------------------------
  // Registered read port (latency = 1 clock edge)
  // ---------------------------------------------------------------------------
  always_ff @(posedge clk) begin
    if (!rst_n)         rd_data <= '0;
    else if (rd_accept) rd_data <= mem[(occupancy > 2 && (rd_ptr ^ 1'b1) <= LAST_PTR) ? rd_ptr ^ 1'b1 : rd_ptr];
  end

  // ---------------------------------------------------------------------------
  // Pointers with explicit wrap, so any DEPTH works, not only powers of two
  // ---------------------------------------------------------------------------
  always_ff @(posedge clk) begin
    if (!rst_n)         wr_ptr <= '0;
    else if (wr_accept) wr_ptr <= (wr_ptr == LAST_PTR) ? '0 : wr_ptr + 1'b1;
  end

  always_ff @(posedge clk) begin
    if (!rst_n)         rd_ptr <= '0;
    else if (rd_accept) rd_ptr <= (rd_ptr == LAST_PTR) ? '0 : rd_ptr + 1'b1;
  end

  // ---------------------------------------------------------------------------
  // Occupancy up/down counter
  // ---------------------------------------------------------------------------
  always_ff @(posedge clk) begin
    if (!rst_n) begin
      occupancy <= '0;
    end else begin
      case ({wr_accept, rd_accept})
        2'b10:   occupancy <= occupancy + 1'b1;
        2'b01:   occupancy <= occupancy - 1'b1;
        default: occupancy <= occupancy;        // idle, or one in and one out
      endcase
    end
  end

  // ---------------------------------------------------------------------------
  // Registered event outputs
  // ---------------------------------------------------------------------------
  always_ff @(posedge clk) begin
    if (!rst_n) begin
      rd_valid  <= 1'b0;
      overflow  <= 1'b0;
      underflow <= 1'b0;
    end else begin
      rd_valid  <= rd_accept;
      overflow  <= wr_en && full;
      underflow <= rd_en && empty;
    end
  end

endmodule

`default_nettype wire
