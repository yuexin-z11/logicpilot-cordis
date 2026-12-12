module parity_mux(input [15:0] p, input [1:0] n, output result);
  wire [3:0] parity = {^p[15:12], ^p[11:8], ^p[7:4], ^p[3:0]};
  assign result = parity[n];
endmodule
