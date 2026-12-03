// mux2 (broken 2): bit 0 always comes from a
`timescale 1ns / 1ps
module mux2 (
    input  [7:0] a,
    input  [7:0] b,
    input        sel,
    output [7:0] y
);
    // bug: bit 0 should follow sel like the others
    assign y = sel ? {b[7:1], a[0]} : a;
endmodule
