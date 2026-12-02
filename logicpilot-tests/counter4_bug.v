// counter4 (broken): 4-bit up counter that ignores enable
`timescale 1ns / 1ps
module counter4 (
    input            clk,
    input            rst,
    input            en,
    output reg [3:0] q
);
    always @(posedge clk) begin
        if (rst)
            q <= 4'd0;
        // bug: should only count when en = 1
        else
            q <= q + 4'd1;
    end
endmodule
