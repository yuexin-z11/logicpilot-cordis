// tb_fatal: aborts with $fatal partway through
`timescale 1ns / 1ps
module tb_fatal;
    initial begin
        $display("TEST 0 PASS");
        $fatal(1, "assertion failed: y mismatch");
    end
endmodule
