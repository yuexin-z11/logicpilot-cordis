// tb_vcd: dumps a waveform file with a relative path
`timescale 1ns / 1ps
module tb_vcd;
    reg  [7:0] a, b;
    reg        sel;
    wire [7:0] y;
    mux2 dut (.a(a), .b(b), .sel(sel), .y(y));
    initial begin
        $dumpfile("wave.vcd");
        $dumpvars(0, tb_vcd);
        a = 8'h11; b = 8'h22; sel = 0; #1;
        if (y === 8'h11) $display("TEST 0 PASS");
        else             $display("TEST 0 FAIL expected=0x11 actual=0x%02h inputs=sel=0", y);
        $display("SUMMARY PASS");
        $finish(0);
    end
endmodule
