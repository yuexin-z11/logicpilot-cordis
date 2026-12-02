// mux2 (broken): 8-bit 2:1 multiplexer with the select inverted
`timescale 1ns / 1ps
module mux2 (
    input  [7:0] a,
    input  [7:0] b,
    input        sel,
    output [7:0] y
);
    // bug: should be sel ? b : a
    assign y = sel ? a : b;
endmodule
