module add_select(input [3:0] a, b, input choose, output [4:0] y);
  wire [4:0] added = {1'b0, a} + {1'b0, b};
  assign y = choose ? added : {1'b0, a ^ b};
endmodule
