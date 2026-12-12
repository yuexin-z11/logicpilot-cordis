// alu8: 8-bit ALU (add, sub, and, or, xor, signed less-than, shifts) with a zero flag
module alu8 (
    input  [7:0] a,
    input  [7:0] b,
    // op: 0 = add, 1 = sub, 2 = and, 3 = or, 4 = xor, 5 = slt, 6 = shl, 7 = shr
    input  [2:0] op,
    output reg [7:0] y,
    output       zero
);
    always @* begin
        case (op)
            3'd0: y = a + b;
            3'd1: y = a - b;
            3'd2: y = a & b;
            3'd3: y = a | b;
            3'd4: y = a ^ b;
            3'd5: y = {7'd0, $signed(a) < $signed(b)};
            3'd6: y = a << b[2:0];
            default: y = a >> b[2:0];
        endcase
    end
    assign zero = (y == 8'd0);
endmodule
