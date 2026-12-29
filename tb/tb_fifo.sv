// -----------------------------------------------------------------------------
// tb_fifo : portable self-checking SystemVerilog testbench
//
// Uses only constructs that both Icarus Verilog and Verilator execute, so the
// same checks run on two unrelated simulators. The reference is a SystemVerilog
// queue. Checks here are immediate (procedural) checks, NOT concurrent SVA.
//
// Plusargs:  +SEED=<n>  +CYCLES=<n>  +VCD=<file>
// Exit:      prints "TB_RESULT: PASS|FAIL"; $fatal on failure.
// -----------------------------------------------------------------------------
`timescale 1ns / 1ps

module tb_fifo #(
    parameter int DATA_WIDTH = 8,
    parameter int DEPTH      = 16
);
  localparam int OCC_W = $clog2(DEPTH + 1);

  logic                  clk = 1'b0;
  logic                  rst_n, wr_en, rd_en;
  logic [DATA_WIDTH-1:0] wr_data, rd_data;
  logic                  rd_valid, full, empty, overflow, underflow;
  logic [OCC_W-1:0]      occupancy;

  sync_fifo #(.DATA_WIDTH(DATA_WIDTH), .DEPTH(DEPTH)) dut (
      .clk(clk), .rst_n(rst_n), .wr_en(wr_en), .rd_en(rd_en), .wr_data(wr_data),
      .rd_data(rd_data), .rd_valid(rd_valid), .full(full), .empty(empty),
      .occupancy(occupancy), .overflow(overflow), .underflow(underflow));

  always #5 clk = ~clk;

  // ---- Reference model ------------------------------------------------------
  logic [DATA_WIDTH-1:0] q[$];
  logic [DATA_WIDTH-1:0] exp_data;
  logic                  exp_valid, exp_ovf, exp_unf;
  int                    errors = 0, checks = 0, cycle = 0;
  int                    seed, cycles;
  string                 phase;

  task automatic check(input string what, input logic [63:0] act, input logic [63:0] exp);
    checks++;
    if (act !== exp) begin          // !== so that X or Z is an error
      errors++;
      if (errors <= 15)
        $display("[TB-FAIL] cycle=%0d phase=%s check=%s expected=%0h actual=%0h seed=%0d",
                 cycle, phase, what, exp, act, seed);
    end
  endtask

  // Apply one request for one rising edge, then check every output.
  task automatic tick(input logic rn, input logic w, input logic r,
                      input logic [DATA_WIDTH-1:0] d);
    int level;    // entries held just ahead of the edge
    rst_n = rn; wr_en = w; rd_en = r; wr_data = d;
    level = q.size();
    if (!rn) begin
      q.delete();
      exp_data = '0; exp_valid = 0; exp_ovf = 0; exp_unf = 0;
    end else begin
      exp_valid = r && (level > 0);
      exp_unf   = r && (level == 0);
      exp_ovf   = w && (level == DEPTH);
      if (exp_valid) exp_data = q.pop_front();
      if (w && level < DEPTH) q.push_back(d);
    end
    @(posedge clk);
    #1;                             // past all nonblocking updates
    cycle++;
    check("rd_data",   64'(rd_data),   64'(exp_data));
    check("rd_valid",  64'(rd_valid),  64'(exp_valid));
    check("occupancy", 64'(occupancy), 64'(q.size()));
    check("full",      64'(full),      64'(q.size() == DEPTH));
    check("empty",     64'(empty),     64'(q.size() == 0));
    check("overflow",  64'(overflow),  64'(exp_ovf));
    check("underflow", 64'(underflow), 64'(exp_unf));
  endtask

  function automatic logic [DATA_WIDTH-1:0] rnd();
    return DATA_WIDTH'({$urandom, $urandom});
  endfunction

  initial begin
    string vcd;
    if (!$value$plusargs("SEED=%d", seed))     seed = 1;
    if (!$value$plusargs("CYCLES=%d", cycles)) cycles = 5000;
    if ($value$plusargs("VCD=%s", vcd)) begin
      $dumpfile(vcd);
      $dumpvars(0, tb_fifo);
    end
    void'($urandom(seed));

    phase = "reset";          repeat (3) tick(0, 1, 1, '1);
    phase = "underflow";      repeat (2) tick(1, 0, 1, '0);
    phase = "both_at_empty";  tick(1, 1, 1, rnd());
    phase = "fill";           repeat (DEPTH) tick(1, 1, 0, rnd());
    phase = "overflow";       repeat (2) tick(1, 1, 0, rnd());
    phase = "both_at_full";   repeat (3 * DEPTH) tick(1, 1, 1, rnd());
    phase = "drain";          repeat (DEPTH + 1) tick(1, 0, 1, '0);
    phase = "idle";           repeat (3) tick(1, 0, 0, rnd());
    phase = "reset_partial";  repeat ((DEPTH + 1) / 2) tick(1, 1, 0, rnd());
                              tick(0, 1, 1, '1);
    phase = "random";
    for (int i = 0; i < cycles; i++) begin
      // Alternate write-heavy and read-heavy stretches to visit both ends.
      int pw, pr;
      pw = ((i / (4 * DEPTH + 8)) % 2 == 0) ? 80 : 35;
      pr = 115 - pw;
      tick(($urandom % 200) != 0, int'($urandom % 100) < pw, int'($urandom % 100) < pr, rnd());
    end

    $display("TB_SUMMARY: width=%0d depth=%0d seed=%0d cycles=%0d checks=%0d errors=%0d",
             DATA_WIDTH, DEPTH, seed, cycle, checks, errors);
    if (errors != 0 || checks == 0) begin
      $display("TB_RESULT: FAIL");
      $fatal(1, "tb_fifo failed");
    end
    $display("TB_RESULT: PASS");
    $finish;
  end
endmodule
