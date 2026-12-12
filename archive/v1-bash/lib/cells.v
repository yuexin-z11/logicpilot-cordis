// cells: behavioral models of lib/tiny.genlib, used by the Yosys equivalence check
module BUF(input A, output Y); assign Y = A; endmodule
module INV(input A, output Y); assign Y = ~A; endmodule
module NAND2(input A, B, output Y); assign Y = ~(A & B); endmodule
module NOR2(input A, B, output Y); assign Y = ~(A | B); endmodule
module AND2(input A, B, output Y); assign Y = A & B; endmodule
module OR2(input A, B, output Y); assign Y = A | B; endmodule
module XOR2(input A, B, output Y); assign Y = A ^ B; endmodule
module XNOR2(input A, B, output Y); assign Y = ~(A ^ B); endmodule
module AOI21(input A, B, C, output Y); assign Y = ~((A & B) | C); endmodule
module OAI21(input A, B, C, output Y); assign Y = ~((A | B) & C); endmodule
module MUX2(input A, B, S, output Y); assign Y = S ? B : A; endmodule
module ZERO(output Y); assign Y = 1'b0; endmodule
module ONE(output Y); assign Y = 1'b1; endmodule
