// tb_mux2: checks both select values over several data patterns
`timescale 1ns / 1ps
module tb_mux2;
    reg  [7:0] a, b;
    reg        sel;
    wire [7:0] y;

    reg  [7:0] pat_a [0:4];
    reg  [7:0] pat_b [0:4];
    reg  [7:0] expected;
    integer p, s, n, fails;

    mux2 dut (.a(a), .b(b), .sel(sel), .y(y));

    initial begin
        // data patterns (a, b): opposites, checkerboards, distinct, equal
        pat_a[0] = 8'h00; pat_b[0] = 8'hFF;
        pat_a[1] = 8'hFF; pat_b[1] = 8'h00;
        pat_a[2] = 8'hA5; pat_b[2] = 8'h5A;
        pat_a[3] = 8'h12; pat_b[3] = 8'h34;
        pat_a[4] = 8'h3C; pat_b[4] = 8'h3C;

        fails = 0;
        n = 0;
        for (p = 0; p < 5; p = p + 1) begin
            for (s = 0; s < 2; s = s + 1) begin
                a = pat_a[p];
                b = pat_b[p];
                sel = s;
                #1;
                expected = sel ? b : a;
                if (y === expected)
                    $display("TEST %0d PASS", n);
                else begin
                    fails = fails + 1;
                    $display("TEST %0d FAIL expected=0x%02h actual=0x%02h inputs=a=0x%02h,b=0x%02h,sel=%0d",
                             n, expected, y, a, b, sel);
                end
                n = n + 1;
            end
        end
        if (fails == 0) $display("SUMMARY PASS");
        else            $display("SUMMARY FAIL %0d of %0d failed", fails, n);
        $finish(0);
    end
endmodule
