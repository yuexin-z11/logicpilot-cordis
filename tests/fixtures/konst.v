// konst: outputs that are constant, so the netlist has no logic path
module konst(input a, output y, output z);
  assign y = 1;
  assign z = a & ~a;
endmodule
