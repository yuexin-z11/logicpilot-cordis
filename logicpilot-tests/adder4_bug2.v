// adder4 (broken 2): carry-out taken from the wrong stage
`timescale 1ns / 1ps
module adder4 (
    input  [3:0] a,
    input  [3:0] b,
    input        cin,
    output [3:0] sum,
    output       cout
);
    // c[i] = carry into stage i
    wire [4:0] c;
    assign c[0] = cin;

    genvar i;
    generate
        for (i = 0; i < 4; i = i + 1) begin : stage
            // full adder: s = a ^ b ^ c, carry = majority(a, b, c)
            assign sum[i]   = a[i] ^ b[i] ^ c[i];
            assign c[i + 1] = (a[i] & b[i]) | (a[i] & c[i]) | (b[i] & c[i]);
        end
    endgenerate

    // bug: should be c[4]
    assign cout = c[3];
endmodule
