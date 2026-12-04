// mux2 (undriven): y is never assigned, so it reads as z
`timescale 1ns / 1ps
module mux2 (
    input  [7:0] a,
    input  [7:0] b,
    input        sel,
    output [7:0] y
);
endmodule
