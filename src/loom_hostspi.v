// Host port: SPI target (mode 0, MSB first), oversampled by the system clock.
// SCK must be at most clk/8. A transaction, with CS low:
//   byte 0: command  0x80 | ... = write, 0x00 = read
//   byte 1: register address
//   then 32-bit words, MSB first. Write: every word is written to the register.
//   Read: every word is a fresh read of the register (so a burst drains a FIFO).
// MISO presents the read word from the rising SCK edge that ends the address byte (or the previous
// word) onward; the host samples on rising edges.
`default_nettype none
module loom_hostspi (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        sck_in,
    input  wire        cs_n_in,
    input  wire        mosi_in,
    output wire        miso,
    // register bus
    output reg         we,
    output reg         re,
    output reg  [7:0]  addr,
    output reg  [31:0] wdata,
    input  wire [31:0] rdata
);
    reg [2:0] sck_s, cs_s, mosi_s;
    always @(posedge clk) begin
        sck_s  <= {sck_s[1:0], sck_in};
        cs_s   <= {cs_s[1:0], cs_n_in};
        mosi_s <= {mosi_s[1:0], mosi_in};
    end
    wire sck_rise = sck_s[1] && !sck_s[2];
    wire active   = !cs_s[1];
    wire bit_in   = mosi_s[1];

    reg [5:0]  nbits;        // bits received in the current byte/word
    reg [1:0]  phase;        // 0 command, 1 address, 2 data words
    reg        is_write;
    reg [31:0] sr_in, sr_out;
    assign miso = sr_out[31];

    always @(posedge clk) begin
        we <= 1'b0;
        re <= 1'b0;
        if (!rst_n || !active) begin
            nbits <= 0; phase <= 0; sr_in <= 0;
            if (!rst_n) begin sr_out <= 0; addr <= 0; wdata <= 0; is_write <= 0; end
        end else if (sck_rise) begin
            sr_in <= {sr_in[30:0], bit_in};
            case (phase)
            2'd0: if (nbits == 7) begin
                      is_write <= sr_in[6];          // first bit of the command byte
                      phase <= 1; nbits <= 0;
                  end else nbits <= nbits + 1'b1;
            2'd1: if (nbits == 7) begin
                      addr <= {sr_in[6:0], bit_in};
                      phase <= 2; nbits <= 0;
                      if (!is_write) re <= 1'b1;     // read now; data is on MISO next cycle
                  end else nbits <= nbits + 1'b1;
            default: begin
                if (nbits == 31) begin
                    nbits <= 0;
                    if (is_write) begin we <= 1'b1; wdata <= {sr_in[30:0], bit_in}; end
                    else re <= 1'b1;
                end else nbits <= nbits + 1'b1;
                if (!is_write && nbits != 31) sr_out <= {sr_out[30:0], 1'b0};
            end
            endcase
        end
        if (re) sr_out <= rdata;                     // capture the register as it was read
    end
endmodule
`default_nettype wire
