// tb_freeform: checks the mux but prints its own format, not TEST/SUMMARY
`timescale 1ns / 1ps
module tb_freeform;
    reg  [7:0] a, b;
    reg        sel;
    wire [7:0] y;
    mux2 dut (.a(a), .b(b), .sel(sel), .y(y));
    initial begin
        a = 8'h11; b = 8'h22; sel = 1; #1;
        if (y !== 8'h22) $display("ERROR: sel=1 gave %h, wanted 22", y);
        else             $display("ok: sel=1 gave 22");
        $finish(0);
    end
endmodule
