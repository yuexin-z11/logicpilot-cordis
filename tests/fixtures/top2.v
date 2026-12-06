// top2: two modules, a parameter and hierarchy that must be flattened
module inv #(parameter W = 4) (input [W-1:0] a, output [W-1:0] y);
  assign y = ~a;
endmodule
module top2(input [3:0] a, b, output [3:0] y);
  wire [3:0] t;
  inv u (.a(a), .y(t));
  assign y = t & b;
endmodule
