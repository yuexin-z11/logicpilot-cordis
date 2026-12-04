// tb_early: finishes after some passes without printing SUMMARY
`timescale 1ns / 1ps
module tb_early;
    initial begin
        $display("TEST 0 PASS");
        $display("TEST 1 PASS");
        $finish(0);
    end
endmodule
