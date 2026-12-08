// 32-bit FIFO, DEPTH entries (power of two), one push and one pop per cycle.
`default_nettype none
module loom_fifo #(parameter DEPTH = 2, parameter AW = 1) (
    input  wire        clk,
    input  wire        clear,
    input  wire        push,
    input  wire [31:0] wdata,
    input  wire        pop,
    output wire [31:0] rdata,
    output wire [2:0]  level,
    output wire        empty,
    output wire        full
);
    reg [31:0] mem [0:DEPTH-1];
    reg [AW-1:0] rp, wp;
    reg [AW:0]   cnt;
    assign rdata = mem[rp];
    assign level = {{(2 - AW){1'b0}}, cnt};
    assign empty = cnt == 0;
    assign full  = cnt == DEPTH;
    wire do_pop  = pop && !empty;
    wire do_push = push && !full;        // a full FIFO refuses a write, even if it is read in the same cycle
    always @(posedge clk) begin
        if (clear) begin
            rp <= 0; wp <= 0; cnt <= 0;
        end else begin
            if (do_push) begin
                mem[wp] <= wdata;
                wp <= wp + 1'b1;
            end
            if (do_pop) rp <= rp + 1'b1;
            cnt <= cnt + do_push - do_pop;
        end
    end
endmodule
`default_nettype wire
