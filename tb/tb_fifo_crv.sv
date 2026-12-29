// -----------------------------------------------------------------------------
// tb_fifo_crv : class-based, constrained-random SystemVerilog testbench
//
// Structure follows the usual layered testbench:
//   fifo_txn -> generator -> mailbox -> driver -> DUT -> monitor -> mailbox
//                                                          -> scoreboard
//                                                          -> covergroup
// Stimulus uses real `rand` variables and `constraint` blocks solved at run time
// (Verilator calls an SMT solver, z3 here). This is plain SystemVerilog and is
// NOT UVM: no uvm_pkg, factory, phases or sequencer are used.
//
// Simulator: Verilator >= 5.05x. Icarus Verilog cannot run this file.
// Plusargs: +SEED=<n> +TXNS=<n>
// -----------------------------------------------------------------------------
`timescale 1ns / 1ps

interface fifo_if #(parameter int W = 8, parameter int OCC_W = 5) (input logic clk);
  logic             rst_n, wr_en, rd_en;
  logic [W-1:0]     wr_data, rd_data;
  logic             rd_valid, full, empty, overflow, underflow;
  logic [OCC_W-1:0] occupancy;
endinterface

module tb_fifo_crv #(
    parameter int DATA_WIDTH = 8,
    parameter int DEPTH      = 16
);
  localparam int OCC_W = $clog2(DEPTH + 1);
  typedef logic [DATA_WIDTH-1:0] data_t;
  typedef enum int {BALANCED, WRITE_HEAVY, READ_HEAVY, IDLE_HEAVY} mode_e;

  logic clk = 1'b0;
  always #5 clk = ~clk;

  fifo_if #(.W(DATA_WIDTH), .OCC_W(OCC_W)) vif (.clk(clk));

  sync_fifo #(.DATA_WIDTH(DATA_WIDTH), .DEPTH(DEPTH)) dut (
      .clk(clk), .rst_n(vif.rst_n), .wr_en(vif.wr_en), .rd_en(vif.rd_en),
      .wr_data(vif.wr_data), .rd_data(vif.rd_data), .rd_valid(vif.rd_valid),
      .full(vif.full), .empty(vif.empty), .occupancy(vif.occupancy),
      .overflow(vif.overflow), .underflow(vif.underflow));

  // ---- Transaction ----------------------------------------------------------
  // One transaction is a request held for `len` cycles.
  class fifo_txn;
    rand bit                  wr, rd, do_reset;
    rand bit [DATA_WIDTH-1:0] data;
    rand int unsigned         len;
    mode_e                    mode;

    constraint c_mode {
      mode == BALANCED    -> {wr, rd} dist {2'b00 := 1, 2'b01 := 3, 2'b10 := 3, 2'b11 := 3};
      mode == WRITE_HEAVY -> {wr, rd} dist {2'b00 := 1, 2'b01 := 1, 2'b10 := 6, 2'b11 := 2};
      mode == READ_HEAVY  -> {wr, rd} dist {2'b00 := 1, 2'b01 := 6, 2'b10 := 1, 2'b11 := 2};
      mode == IDLE_HEAVY  -> {wr, rd} dist {2'b00 := 6, 2'b01 := 1, 2'b10 := 1, 2'b11 := 1};
    }
    constraint c_len   { len inside {[1 : DEPTH + 2]}; (!wr && !rd) -> len <= 3; }
    constraint c_reset { do_reset dist {1'b0 := 60, 1'b1 := 1}; do_reset -> len <= 2; }
  endclass

  // What the monitor sees in one cycle.
  typedef struct {
    int    cycle;
    logic  rst_n, wr, rd;
    data_t wdata, rdata;
    logic  valid, full, empty, ovf, unf;
    int    occ;
  } sample_t;

  int errors = 0, checks = 0, txns_done = 0, seed, txns;
  bit drained = 1'b0;

  mailbox #(fifo_txn) gen2drv = new(4);
  mailbox #(sample_t) mon2scb = new();

  // ---- Functional coverage (SystemVerilog covergroup) -------------------------
  sample_t cs;
  covergroup cg_fifo;
    option.per_instance = 1;
    cp_level: coverpoint cs.occ {
      bins empty = {0};
      bins mid   = {[1 : DEPTH - 1]};
      bins full  = {DEPTH};
    }
    cp_wr: coverpoint cs.wr;
    cp_rd: coverpoint cs.rd;
    cp_rst: coverpoint cs.rst_n { bins active = {0}; bins released = {1}; }
    x_level_req: cross cp_level, cp_wr, cp_rd;
    x_level_rst: cross cp_level, cp_rst;
  endgroup
  cg_fifo cg = new;

  // ---- Generator --------------------------------------------------------------
  task automatic generator();
    for (int i = 0; i < txns; i++) begin
      fifo_txn t;
      t = new;
      t.mode = mode_e'((i / 25) % 4);
      if (t.randomize() == 0) $fatal(1, "randomize() failed");
      // Independent check that the solver respected the constraints.
      if (t.len < 1 || t.len > DEPTH + 2 || (!t.wr && !t.rd && t.len > 3))
        $fatal(1, "constraint violated");
      gen2drv.put(t);
    end
  endtask

  // ---- Driver -------------------------------------------------------------------
  task automatic driver();
    fifo_txn t;
    for (int i = 0; i < txns; i++) begin
      gen2drv.get(t);
      for (int k = 0; k < int'(t.len); k++) begin
        vif.rst_n   = !t.do_reset;
        vif.wr_en   = t.wr;
        vif.rd_en   = t.rd;
        vif.wr_data = t.data + data_t'(k);
        @(posedge clk);
        #1;
      end
      txns_done++;
    end
    vif.rst_n = 1'b1; vif.wr_en = 1'b0; vif.rd_en = 1'b0;
    repeat (3) @(posedge clk);
    drained = 1'b1;
  endtask

  // ---- Monitor: samples settled pins on the falling edge ---------------------------
  task automatic monitor();
    sample_t s;
    int n = 0;
    forever begin
      @(negedge clk);
      s.cycle = n++;
      s.rst_n = vif.rst_n;  s.wr    = vif.wr_en;    s.rd    = vif.rd_en;
      s.wdata = vif.wr_data; s.rdata = vif.rd_data;  s.valid = vif.rd_valid;
      s.full  = vif.full;    s.empty = vif.empty;    s.ovf   = vif.overflow;
      s.unf   = vif.underflow; s.occ = int'(vif.occupancy);
      mon2scb.put(s);
      cs = s;
      cg.sample();
    end
  endtask

  // ---- Scoreboard with a queue reference --------------------------------------------
  function automatic void compare(input string what, input int cyc,
                                  input logic [63:0] act, input logic [63:0] exp);
    checks++;
    if (act !== exp) begin
      errors++;
      if (errors <= 15)
        $display("[TB-FAIL] cycle=%0d check=%s expected=%0h actual=%0h seed=%0d",
                 cyc, what, exp, act, seed);
    end
  endfunction

  task automatic scoreboard();
    data_t   q[$];
    data_t   xd = '0;
    logic    xv = 0, xo = 0, xu = 0;
    sample_t s;
    int      level;
    forever begin
      mon2scb.get(s);
      compare("rd_data",   s.cycle, 64'(s.rdata), 64'(xd));
      compare("rd_valid",  s.cycle, 64'(s.valid), 64'(xv));
      compare("occupancy", s.cycle, 64'(s.occ),   64'(q.size()));
      compare("full",      s.cycle, 64'(s.full),  64'(q.size() == DEPTH));
      compare("empty",     s.cycle, 64'(s.empty), 64'(q.size() == 0));
      compare("overflow",  s.cycle, 64'(s.ovf),   64'(xo));
      compare("underflow", s.cycle, 64'(s.unf),   64'(xu));
      level = q.size();
      if (!s.rst_n) begin
        q.delete(); xd = '0; xv = 0; xo = 0; xu = 0;
      end else begin
        xv = s.rd && level > 0;
        xu = s.rd && level == 0;
        xo = s.wr && level == DEPTH;
        if (xv) xd = q.pop_front();
        if (s.wr && level < DEPTH) q.push_back(s.wdata);
      end
    end
  endtask

  initial begin
    if (!$value$plusargs("SEED=%d", seed)) seed = 1;
    if (!$value$plusargs("TXNS=%d", txns)) txns = 400;
    vif.rst_n = 1'b0; vif.wr_en = 1'b0; vif.rd_en = 1'b0; vif.wr_data = '0;
    repeat (2) @(posedge clk);
    #1;
    fork
      generator();
      driver();
      monitor();
      scoreboard();
    join_none
    wait (drained);
    @(posedge clk);
    $display("TB_COVERAGE: level=%0.1f level_x_req=%0.1f level_x_rst=%0.1f",
             cg.cp_level.get_inst_coverage(), cg.x_level_req.get_inst_coverage(),
             cg.x_level_rst.get_inst_coverage());
    $display("TB_SUMMARY: width=%0d depth=%0d seed=%0d txns=%0d checks=%0d errors=%0d",
             DATA_WIDTH, DEPTH, seed, txns_done, checks, errors);
    if (errors != 0 || checks == 0 || txns_done != txns) begin
      $display("TB_RESULT: FAIL");
      $fatal(1, "tb_fifo_crv failed");
    end
    $display("TB_RESULT: PASS");
    $finish;
  end
endmodule
