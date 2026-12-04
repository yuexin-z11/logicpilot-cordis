// rom: 4-entry ROM loaded from rom.hex with a relative path
`timescale 1ns / 1ps
module rom (
    input  [1:0] addr,
    output [7:0] data
);
    reg [7:0] mem [0:3];
    initial $readmemh("rom.hex", mem);
    assign data = mem[addr];
endmodule
