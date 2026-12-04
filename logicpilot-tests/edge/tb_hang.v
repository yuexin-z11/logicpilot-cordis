// tb_hang: never calls $finish, so the simulation runs forever
`timescale 1ns / 1ps
module tb_hang;
    reg clk = 0;
    always #5 clk = ~clk;
    initial $display("TEST 0 PASS");
endmodule
