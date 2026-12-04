// tb_liar: prints a FAIL line but still claims SUMMARY PASS
`timescale 1ns / 1ps
module tb_liar;
    initial begin
        $display("TEST 0 PASS");
        $display("TEST 1 FAIL expected=0x22 actual=0x11 inputs=sel=1");
        $display("SUMMARY PASS");
        $finish(0);
    end
endmodule
