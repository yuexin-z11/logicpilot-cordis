module sat_compare(input [5:0] a, b, input carry, output [5:0] result, output is_max);
  wire [6:0] sum = {1'b0, a} + {1'b0, b} + {6'b0, carry};
  assign is_max = sum >= 7'd63;
  assign result = is_max ? 6'd63 : sum[5:0];
endmodule
