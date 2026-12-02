// adder4: 4-bit ripple-carry adder, {cout, sum} = a + b + cin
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

    assign cout = c[4];
endmodule
