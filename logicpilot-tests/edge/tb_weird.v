// tb_weird: x values, leading zeros, negatives, huge numbers and control chars in output
`timescale 1ns / 1ps
module tb_weird;
    initial begin
        $display("TEST 0 FAIL expected=08 actual=09 inputs=leading_zero");
        $display("TEST 1 FAIL expected=-3 actual=5 inputs=negative");
        $display("TEST 2 FAIL expected=0x1f actual=0xzz inputs=hex_z");
        $display("TEST 3 FAIL expected=4'b1010 actual=4'b10x0 inputs=verilog_literal");
        $display("TEST 4 FAIL expected=123456789012345678901234567890 actual=1 inputs=huge");
        $display("TEST 5 FAIL expected=1 actual=0 inputs=ctrl%c%c", 8'd7, 8'd27);
        $display("SUMMARY FAIL 6 of 6 failed");
        $finish(0);
    end
endmodule
