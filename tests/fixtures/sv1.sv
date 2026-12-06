// sv1: SystemVerilog logic and always_comb
module sv1(input logic [3:0] a, b, output logic [3:0] y);
  always_comb y = a ^ b;
endmodule
