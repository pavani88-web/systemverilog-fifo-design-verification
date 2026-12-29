// Short DEPTH=4 scenario that visits every interesting event once, used to make
// the documented waveforms (scripts/make_waveforms.py). It demonstrates; the
// pass/fail checking lives in the other testbenches.
`timescale 1ns / 1ps

module tb_waves;
  logic       clk = 1'b0;
  logic       rst_n = 1'b0, wr_en = 1'b0, rd_en = 1'b0;
  logic [7:0] wr_data = '0, rd_data;
  logic       rd_valid, full, empty, overflow, underflow;
  logic [2:0] occupancy;

  sync_fifo #(.DATA_WIDTH(8), .DEPTH(4)) dut (
      .clk(clk), .rst_n(rst_n), .wr_en(wr_en), .rd_en(rd_en), .wr_data(wr_data),
      .rd_data(rd_data), .rd_valid(rd_valid), .full(full), .empty(empty),
      .occupancy(occupancy), .overflow(overflow), .underflow(underflow));

  always #5 clk = ~clk;

  task automatic tick(input logic w, input logic r, input logic [7:0] d);
    wr_en = w; rd_en = r; wr_data = d;
    @(posedge clk);
    #1;
  endtask

  initial begin
    string vcd;
    if (!$value$plusargs("VCD=%s", vcd)) vcd = "tb_waves.vcd";
    $dumpfile(vcd);
    $dumpvars(0, tb_waves);
    #1;
    tick(0, 0, 8'h00); tick(0, 0, 8'h00);      // edges 0-1   reset
    rst_n = 1'b1;
    tick(1, 0, 8'hA1);                         // edge  2     write
    tick(0, 1, 8'h00);                         // edge  3     read, data after this edge
    tick(0, 1, 8'h00);                         // edge  4     underflow
    tick(1, 0, 8'hB1); tick(1, 0, 8'hB2);      // edges 5-8   fill; write pointer wraps
    tick(1, 0, 8'hB3); tick(1, 0, 8'hB4);
    tick(1, 0, 8'hEE);                         // edge  9     overflow, EE is dropped
    tick(1, 1, 8'hEF);                         // edge 10     both at full: read only
    tick(1, 1, 8'hC1);                         // edge 11     both accepted, level holds
    tick(0, 1, 8'h00); tick(0, 1, 8'h00);      // edges 12-14 drain; read pointer wraps
    tick(0, 1, 8'h00);
    tick(1, 1, 8'hD1);                         // edge 15     both at empty: write only
    tick(0, 1, 8'h00);                         // edge 16
    tick(0, 0, 8'h00); tick(0, 0, 8'h00);      // edges 17-18 idle
    $finish;
  end
endmodule
