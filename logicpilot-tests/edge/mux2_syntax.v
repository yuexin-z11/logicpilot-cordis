// mux2 (syntax error): missing semicolon on the assign
`timescale 1ns / 1ps
module mux2 (
    input  [7:0] a,
    input  [7:0] b,
    input        sel,
    output [7:0] y
);
    assign y = sel ? b : a
endmodule
