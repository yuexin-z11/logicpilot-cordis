// mux2: 8-bit 2:1 multiplexer, sel = 0 -> a, sel = 1 -> b
`timescale 1ns / 1ps
module mux2 (
    input  [7:0] a,
    input  [7:0] b,
    input        sel,
    output [7:0] y
);
    assign y = sel ? b : a;
endmodule
