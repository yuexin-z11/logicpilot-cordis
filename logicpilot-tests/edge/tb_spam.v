// tb_spam: prints forever without finishing (runaway output)
`timescale 1ns / 1ps
module tb_spam;
    initial forever begin
        #1 $display("TEST 0 FAIL expected=1 actual=0 inputs=spam");
    end
endmodule
