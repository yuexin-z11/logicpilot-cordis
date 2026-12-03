// counter4 (broken 2): enable has priority over reset
`timescale 1ns / 1ps
module counter4 (
    input            clk,
    input            rst,
    input            en,
    output reg [3:0] q
);
    always @(posedge clk) begin
        // bug: rst should be checked first
        if (en)
            q <= q + 4'd1;
        else if (rst)
            q <= 4'd0;
    end
endmodule
