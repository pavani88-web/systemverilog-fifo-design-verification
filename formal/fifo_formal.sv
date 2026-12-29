// -----------------------------------------------------------------------------
// fifo_formal : formal harness for sync_fifo (read with the yosys-slang frontend)
//
// All inputs are free, so the solver tries every possible request sequence.
// Only assumption: reset is asserted in the first cycle. Reset may also be
// asserted again at any later time.
//
// Ordering proof ("tracked entry"): the solver picks an arbitrary accepted write
// and we follow that one entry. `ahead` counts the entries that must leave
// before it. When it reaches the front and is read, the data must be the value
// that was written. Because the pick is arbitrary, proving it for one entry
// proves it for all entries: nothing lost, duplicated, reordered or corrupted.
//
// The properties use the interface only (black box), apart from the pointer
// range and the "helper" invariants that let k-induction close.
// -----------------------------------------------------------------------------
module fifo_formal #(
    parameter int unsigned DATA_WIDTH = 4,
    parameter int unsigned DEPTH      = 4
) (
    input logic                  clk,
    input logic                  rst_n,
    input logic                  wr_en,
    input logic                  rd_en,
    input logic [DATA_WIDTH-1:0] wr_data,
    input logic                  pick          // free input: "track this write"
);
  localparam int unsigned OCC_W = $clog2(DEPTH + 1);
  localparam int unsigned PTR_W = (DEPTH > 1) ? $clog2(DEPTH) : 1;

  logic [DATA_WIDTH-1:0] rd_data;
  logic                  rd_valid, full, empty, overflow, underflow;
  logic [OCC_W-1:0]      occupancy;

  sync_fifo #(.DATA_WIDTH(DATA_WIDTH), .DEPTH(DEPTH)) dut (.*);

  // ---- Environment ------------------------------------------------------------
  logic past_valid = 1'b0;
  logic p_past_valid = 1'b0;                // two edges done: past state is reachable state
  always_ff @(posedge clk) begin
    past_valid   <= 1'b1;
    p_past_valid <= past_valid;
  end
  always_comb if (!past_valid) assume (!rst_n);

  // ---- Independent bookkeeping from the interface ------------------------------
  wire wr_ok = rst_n && wr_en && (occupancy != OCC_W'(DEPTH));
  wire rd_ok = rst_n && rd_en && (occupancy != '0);

  logic                  p_rst, p_wr, p_rd, p_wr_ok, p_rd_ok, p_full, p_empty;
  logic [OCC_W-1:0]      p_occ;
  logic [DATA_WIDTH-1:0] p_data;
  always_ff @(posedge clk) begin
    p_rst   <= !rst_n;   p_wr    <= wr_en;  p_rd <= rd_en;
    p_wr_ok <= wr_ok;    p_rd_ok <= rd_ok;
    p_full  <= full;     p_empty <= empty;
    p_occ   <= occupancy; p_data <= rd_data;
  end

  // ---- Tracked entry -------------------------------------------------------------
  logic                  tracking = 1'b0;   // the picked entry is inside the FIFO
  logic                  due      = 1'b0;   // it was read by the last edge
  logic [DATA_WIDTH-1:0] value;
  logic [OCC_W-1:0]      ahead;
  always_ff @(posedge clk) begin
    due <= 1'b0;
    if (!rst_n) begin
      tracking <= 1'b0;
    end else if (!tracking) begin
      if (wr_ok && pick) begin
        tracking <= 1'b1;
        value    <= wr_data;
        ahead    <= occupancy - OCC_W'(rd_ok);
      end
    end else if (rd_ok) begin
      if (ahead == '0) begin
        tracking <= 1'b0;
        due      <= 1'b1;
      end else begin
        ahead <= ahead - 1'b1;
      end
    end
  end

  // Location of the tracked entry, used only by the helper invariant.
  wire [PTR_W:0] slot_sum = {1'b0, dut.rd_ptr} + (PTR_W + 1)'(ahead);
  wire [PTR_W:0] slot     = (slot_sum >= (PTR_W + 1)'(DEPTH)) ? slot_sum - (PTR_W + 1)'(DEPTH) : slot_sum;
  wire [PTR_W+1:0] wsum   = (PTR_W + 2)'(dut.rd_ptr) + (PTR_W + 2)'(occupancy);

  always_ff @(posedge clk) begin
    if (past_valid) begin
      // Invariants
      a_occ_range:  assert (occupancy <= OCC_W'(DEPTH));
      a_full_def:   assert (full  == (occupancy == OCC_W'(DEPTH)));
      a_empty_def:  assert (empty == (occupancy == '0));
      a_not_both:   assert (!(full && empty));
      a_wptr_range: assert ((PTR_W + 1)'(dut.wr_ptr) < (PTR_W + 1)'(DEPTH));
      a_rptr_range: assert ((PTR_W + 1)'(dut.rd_ptr) < (PTR_W + 1)'(DEPTH));
      a_ptr_occ:    assert ((wsum >= (PTR_W + 2)'(DEPTH) ? wsum - (PTR_W + 2)'(DEPTH) : wsum)
                            == (PTR_W + 2)'(dut.wr_ptr));
      // Read and write address never collide on accepted accesses
      a_no_collide: assert (!(wr_ok && rd_ok && dut.wr_ptr == dut.rd_ptr));

      // Reset state
      if (p_rst) begin
        a_reset: assert (occupancy == '0 && !full && empty && rd_data == '0 &&
                         !rd_valid && !overflow && !underflow);
      end else begin
        // Occupancy, qualifiers and error pulses after every edge
        a_occ_next: assert (occupancy == p_occ + OCC_W'(p_wr_ok) - OCC_W'(p_rd_ok));
        a_rd_valid: assert (rd_valid  == p_rd_ok);
        a_overflow: assert (overflow  == (p_wr && p_full));
        a_underfl:  assert (underflow == (p_rd && p_empty));
        a_rd_hold:  assert (p_rd_ok || rd_data == p_data);
      end

      // Ordering and data integrity
      if (due) a_order: assert (rd_valid && rd_data == value);

      // Helper invariants (needed by k-induction, themselves proven)
      if (tracking) begin
        h_ahead: assert (ahead < occupancy);
        h_slot:  assert (dut.mem[slot[PTR_W-1:0]] == value);
      end

      // Reachability: shows the proofs above are not vacuous
      c_full:         cover (full);
      c_drained:      cover (due && empty);
      c_full_both:    cover (p_past_valid && p_full && p_wr && p_rd && !p_rst);
      c_track_deep:   cover (tracking && ahead == OCC_W'(DEPTH - 1));
      c_track_done:   cover (due);
      c_reset_full:   cover (p_past_valid && p_rst && p_full);
    end
  end
endmodule
